package main

import (
	"bufio"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/pion/webrtc/v4"
)

var (
	luciSession    = regexp.MustCompile(`^[0-9a-f]{32}$`)
	dialNumber     = regexp.MustCompile(`^\+?[0-9]{2,20}$`)
	mainlandMobile = regexp.MustCompile(`^1[3-9][0-9]{9}$`)
	pcmu           = webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypePCMU, ClockRate: 8000}
)

type call struct {
	Key       string `json:"key"`
	Slot      int    `json:"card"`
	Source    *int   `json:"source"`
	State     string `json:"state"`
	Direction string `json:"direction"`
	Number    string `json:"number"`
}

type request struct {
	Session string                    `json:"session"`
	Action  string                    `json:"action"`
	Source  *int                      `json:"source"`
	Key     string                    `json:"key"`
	Number  string                    `json:"number"`
	Offer   webrtc.SessionDescription `json:"offer"`
}

type session struct {
	id          string
	owner       string
	lastSeen    time.Time
	pending     bool
	actionError string
	pc          *webrtc.PeerConnection
	track       *webrtc.TrackLocalStaticSample
	input       chan voiceFrame
	ctx         context.Context
	cancel      context.CancelFunc
	call        *call
	media       context.CancelFunc
	playing     bool
	failure     bool
	changed     uint64
}

type phone struct {
	ctx     context.Context
	api     *webrtc.API
	helpers string
	mu      sync.Mutex
	action  sync.Mutex
	current *session
	sims    [2][]call // nil represents an unavailable slot, [] is a verified empty slot.
	epoch   uint64
	sources [2]*int
	history journal
}

func response(w http.ResponseWriter, code int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(value)
}

func failure(w http.ResponseWriter, code int, message string) {
	response(w, code, map[string]string{"error": message})
}

func (p *phone) state(w http.ResponseWriter, r *http.Request) {
	p.mu.Lock()
	defer p.mu.Unlock()
	s := p.current
	state := map[string]any{"sims": p.sims, "sources": p.sources, "connected": false,
		"history_revision": p.history.revision}
	if s != nil && s.owner == r.Header.Get("X-LuCI-Session") && s.id == r.Header.Get("X-Phone-Session") {
		s.lastSeen = time.Now()
		state["pending"] = s.pending
		state["action_error"] = s.actionError
		state["call"] = s.call
		state["connected"] = s.pc.ConnectionState() == webrtc.PeerConnectionStateConnected
		state["audio"] = s.playing
		state["audio_failed"] = s.failure
	}
	response(w, http.StatusOK, state)
}

func decodeRequest(w http.ResponseWriter, r *http.Request) (request, error) {
	var req request
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 64<<10))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&req); err != nil {
		return req, err
	}
	if dec.Decode(new(any)) != io.EOF {
		return req, errors.New("invalid request body")
	}
	return req, nil
}

func (p *phone) connect(w http.ResponseWriter, r *http.Request) {
	req, err := decodeRequest(w, r)
	if err != nil || req.Offer.Type != webrtc.SDPTypeOffer || req.Offer.SDP == "" {
		failure(w, http.StatusBadRequest, "无效的 WebRTC 请求")
		return
	}
	if !p.action.TryLock() {
		failure(w, http.StatusConflict, "电话服务正在处理操作")
		return
	}
	defer p.action.Unlock()
	p.mu.Lock()
	occupied := p.current != nil
	p.mu.Unlock()
	if occupied {
		failure(w, http.StatusConflict, "已有网页客户端连接")
		return
	}
	s, answer, err := p.offer(r.Context(), req.Offer)
	if err != nil {
		log.Printf("WebRTC offer: %v", err)
		failure(w, http.StatusBadRequest, "WebRTC 协商失败")
		return
	}
	p.mu.Lock()
	s.owner = r.Header.Get("X-LuCI-Session")
	s.lastSeen = time.Now()
	p.current = s
	p.mu.Unlock()
	go p.watchPeer(s)
	response(w, http.StatusOK, map[string]any{"session": s.id, "answer": answer})
}

func (p *phone) offer(ctx context.Context, offer webrtc.SessionDescription) (*session, *webrtc.SessionDescription, error) {
	pc, err := p.api.NewPeerConnection(webrtc.Configuration{})
	if err != nil {
		return nil, nil, err
	}
	success := false
	defer func() {
		if !success {
			_ = pc.Close()
		}
	}()
	if err = pc.SetRemoteDescription(offer); err != nil {
		return nil, nil, err
	}
	track, err := webrtc.NewTrackLocalStaticSample(pcmu, "cellular", "f50pro")
	if err != nil {
		return nil, nil, err
	}
	sender, err := pc.AddTrack(track)
	if err != nil {
		return nil, nil, err
	}
	go func() {
		for {
			if _, _, err := sender.ReadRTCP(); err != nil {
				return
			}
		}
	}()
	var key [24]byte
	if _, err = rand.Read(key[:]); err != nil {
		return nil, nil, err
	}
	peerCtx, cancel := context.WithCancel(p.ctx)
	s := &session{id: hex.EncodeToString(key[:]), pc: pc, track: track,
		input: make(chan voiceFrame, 12), ctx: peerCtx, cancel: cancel}
	pc.OnTrack(func(track *webrtc.TrackRemote, _ *webrtc.RTPReceiver) {
		if track.Codec().MimeType == webrtc.MimeTypePCMU {
			readVoice(s, track)
		}
	})
	gathered := webrtc.GatheringCompletePromise(pc)
	answer, err := pc.CreateAnswer(nil)
	if err == nil {
		err = pc.SetLocalDescription(answer)
	}
	if err != nil {
		cancel()
		return nil, nil, err
	}
	select {
	case <-gathered:
		success = true
		return s, pc.LocalDescription(), nil
	case <-ctx.Done():
		cancel()
		return nil, nil, ctx.Err()
	case <-time.After(5 * time.Second):
		cancel()
		return nil, nil, errors.New("ICE candidate gathering timed out")
	}
}

func (p *phone) watchPeer(s *session) {
	ticker := time.NewTicker(time.Second)
	defer ticker.Stop()
	deadline := time.Now().Add(20 * time.Second)
	for range ticker.C {
		switch s.pc.ConnectionState() {
		case webrtc.PeerConnectionStateConnected:
			deadline = time.Now().Add(8 * time.Second)
		case webrtc.PeerConnectionStateFailed, webrtc.PeerConnectionStateClosed:
			p.disconnect(s)
			return
		}
		p.mu.Lock()
		expired := time.Since(s.lastSeen) > 30*time.Second
		p.mu.Unlock()
		if expired || time.Now().After(deadline) || s.ctx.Err() != nil {
			p.disconnect(s)
			return
		}
	}
}

func (p *phone) modem(action string, c call) (*call, error) {
	if c.Source == nil {
		return nil, errors.New("physical SIM unavailable")
	}
	ctx, cancel := context.WithTimeout(context.WithoutCancel(p.ctx), 40*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "python3", filepath.Join(p.helpers, "cellular.py"),
		action, "--slot", strconv.Itoa(c.Slot), "--source", strconv.Itoa(*c.Source),
		"--target", c.Key, "--direction", c.Direction, "--number", c.Number)
	data, err := cmd.Output()
	if err != nil {
		return nil, err
	}
	var updated call
	if err := json.Unmarshal(data, &updated); err != nil {
		return nil, err
	}
	return &updated, nil
}

func (p *phone) disconnect(s *session) {
	p.action.Lock()
	defer p.action.Unlock()
	p.mu.Lock()
	if p.current != s {
		p.mu.Unlock()
		return
	}
	c := s.call
	p.current = nil
	s.cancel()
	p.mu.Unlock()
	_ = s.pc.Close()
	if c != nil {
		if _, err := p.modem("hangup", *c); err != nil {
			log.Print("Modem did not confirm release on WebRTC disconnect")
		}
	}
}

func (p *phone) operate(w http.ResponseWriter, r *http.Request) {
	req, err := decodeRequest(w, r)
	if err != nil {
		failure(w, http.StatusBadRequest, "无效的请求")
		return
	}
	owner := r.Header.Get("X-LuCI-Session")
	if req.Action == "disconnect" {
		p.mu.Lock()
		s := p.current
		if s != nil && s.id == req.Session && s.owner == owner {
			s.cancel()
		}
		p.mu.Unlock()
		w.WriteHeader(http.StatusNoContent)
		return
	}

	if !p.action.TryLock() {
		failure(w, http.StatusConflict, "电话服务正在处理操作")
		return
	}
	continued := false
	defer func() {
		if !continued {
			p.action.Unlock()
		}
	}()
	p.mu.Lock()
	s := p.current
	if s == nil || s.id != req.Session || s.owner != owner || s.ctx.Err() != nil ||
		s.pc.ConnectionState() != webrtc.PeerConnectionStateConnected {
		p.mu.Unlock()
		failure(w, http.StatusConflict, "请先连接网页音频")
		return
	}
	var target call
	switch req.Action {
	case "dial", "answer":
		slot := physicalSlot(p.sources, req.Source)
		if s.call != nil || slot < 0 || p.sims[slot] == nil || len(p.sims[1-slot]) != 0 {
			p.mu.Unlock()
			failure(w, http.StatusConflict, "所选 SIM 不可用或已有通话")
			return
		}
		target.Slot, target.Source = slot, p.sources[slot]
		rows := p.sims[slot]
		if req.Action == "dial" {
			number := modemNumber(req.Number)
			if !dialNumber.MatchString(number) || len(rows) != 0 {
				p.mu.Unlock()
				failure(w, http.StatusConflict, "号码无效或 SIM 正在通话")
				return
			}
			target.Number = number
		} else {
			if len(rows) != 1 || rows[0].State != "ringing-in" || rows[0].Key != req.Key {
				p.mu.Unlock()
				failure(w, http.StatusConflict, "来电状态已改变")
				return
			}
			target = rows[0]
		}
	case "hangup":
		if s.call == nil {
			p.mu.Unlock()
			failure(w, http.StatusConflict, "当前没有网页通话")
			return
		}
		target = *s.call
	default:
		p.mu.Unlock()
		failure(w, http.StatusBadRequest, "操作无效")
		return
	}
	epoch := p.epoch
	s.lastSeen = time.Now()
	s.pending = true
	s.actionError = ""
	p.mu.Unlock()
	continued = true
	go p.completeOperation(s, req.Action, target, epoch)
	w.WriteHeader(http.StatusAccepted)
}

func (p *phone) completeOperation(s *session, action string, target call, epoch uint64) {
	defer p.action.Unlock()
	failed := ""
	defer func() {
		p.mu.Lock()
		s.pending = false
		s.actionError = failed
		p.mu.Unlock()
	}()
	if action == "dial" || action == "answer" {
		prepare, cancel := context.WithTimeout(s.ctx, 25*time.Second)
		err := exec.CommandContext(prepare, "python3", "/usr/libexec/f50pro-audio/prepare-audio").Run()
		cancel()
		if err != nil || s.ctx.Err() != nil {
			failed = "无法初始化通话音频"
			return
		}
	}
	row, err := p.modem(action, target)
	if err != nil {
		failed = "基带未确认操作，请检查 SIM 或通话状态"
		return
	}
	p.mu.Lock()
	if action == "hangup" {
		// The NR0 watcher confirms when the call ends. Stop media immediately.
		if s.media != nil {
			s.media()
		}
		s.call = nil
	} else {
		s.call = row
		s.failure = false
		s.changed = epoch
		if p.epoch != epoch {
			for _, observed := range p.sims[row.Slot] {
				if sameCall(observed, *row) && observed.State == "active" {
					row = &observed
					s.call = row
					break
				}
			}
		}
		p.updateMedia(s)
	}
	p.mu.Unlock()
}

func physicalSlot(sources [2]*int, id *int) int {
	if id != nil {
		for slot, source := range sources {
			if source != nil && *source == *id {
				return slot
			}
		}
	}
	return -1
}

func modemNumber(value string) string {
	value = strings.NewReplacer(" ", "", "-", "", "(", "", ")", "").Replace(strings.TrimSpace(value))
	if strings.HasPrefix(value, "00") && len(value) > 2 {
		value = "+" + value[2:]
	}
	if digits := phoneNumber(value); mainlandMobile.MatchString(digits) {
		return "+86" + digits
	}
	return value
}

func phoneNumber(value string) string {
	if strings.HasPrefix(value, "00") {
		value = "+" + value[2:]
	}
	mainland := strings.TrimPrefix(value, "+")
	if len(mainland) == 13 && strings.HasPrefix(mainland, "861") &&
		mainland[3] >= '3' && mainland[3] <= '9' {
		return mainland[2:]
	}
	return value
}

func sameCall(a, b call) bool {
	return a.Key == b.Key && a.Direction == b.Direction &&
		(a.Source == nil || b.Source == nil || *a.Source == *b.Source) &&
		(a.Number == "" || b.Number == "" || phoneNumber(a.Number) == phoneNumber(b.Number))
}

type modemState struct {
	Sims    [2][]call `json:"sims"`
	Sources [2]*int   `json:"sources"`
}

func (p *phone) observe(state modemState) {
	sims := state.Sims
	for slot, rows := range sims {
		for i := range rows {
			rows[i].Source = state.Sources[slot]
		}
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	p.sims, p.sources = sims, state.Sources
	p.history.observe(sims, time.Now())
	p.epoch++
	s := p.current
	if s == nil || s.call == nil || p.epoch <= s.changed {
		return
	}
	if sims[s.call.Slot] == nil {
		p.updateMedia(s)
		return
	}
	var current *call
	for _, row := range sims[s.call.Slot] {
		if sameCall(row, *s.call) {
			current = &row
			break
		}
	}
	s.call = current
	p.updateMedia(s)
}

func (p *phone) watchModem(path string) {
	dialer := net.Dialer{Timeout: 2 * time.Second}
	for p.ctx.Err() == nil {
		conn, err := dialer.DialContext(p.ctx, "unix", path)
		if err == nil {
			stop := context.AfterFunc(p.ctx, func() { _ = conn.Close() })
			scanner := bufio.NewScanner(conn)
			scanner.Buffer(make([]byte, 4096), 128<<10)
			for scanner.Scan() {
				var state modemState
				if json.Unmarshal(scanner.Bytes(), &state) == nil {
					p.observe(state)
				}
			}
			stop()
			_ = conn.Close()
		}
		p.observe(modemState{})
		select {
		case <-p.ctx.Done():
		case <-time.After(2 * time.Second):
		}
	}
}

func (p *phone) handle(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	owner := r.Header.Get("X-LuCI-Session")
	if !luciSession.MatchString(owner) || owner == strings.Repeat("0", 32) {
		failure(w, http.StatusUnauthorized, "请先登录 LuCI")
		return
	}
	switch {
	case r.URL.Path == "/api/history" && r.Method == http.MethodGet:
		p.showHistory(w)
	case r.URL.Path == "/api/state" && r.Method == http.MethodGet:
		p.state(w, r)
	case r.URL.Path == "/api/connect" && r.Method == http.MethodPost:
		p.connect(w, r)
	case r.URL.Path == "/api/action" && r.Method == http.MethodPost:
		p.operate(w, r)
	default:
		failure(w, http.StatusMethodNotAllowed, "请求方法无效")
	}
}

func rtcAPI(ip net.IP, port int) (*webrtc.API, io.Closer, error) {
	media := &webrtc.MediaEngine{}
	if err := media.RegisterCodec(webrtc.RTPCodecParameters{RTPCodecCapability: pcmu, PayloadType: 0}, webrtc.RTPCodecTypeAudio); err != nil {
		return nil, nil, err
	}
	socket, err := net.ListenUDP("udp4", &net.UDPAddr{IP: ip, Port: port})
	if err != nil {
		return nil, nil, err
	}
	mux := webrtc.NewICEUDPMux(nil, socket)
	settings := webrtc.SettingEngine{}
	settings.SetNetworkTypes([]webrtc.NetworkType{webrtc.NetworkTypeUDP4})
	settings.SetIncludeLoopbackCandidate(ip.IsLoopback())
	settings.SetICEUDPMux(mux)
	settings.SetIPFilter(func(candidate net.IP) bool { return ip.Equal(candidate) })
	api := webrtc.NewAPI(webrtc.WithMediaEngine(media), webrtc.WithSettingEngine(settings))
	return api, mux, nil
}

func controlListener(path string) (net.Listener, *os.File, error) {
	dir, err := os.Stat(filepath.Dir(path))
	if err != nil || !dir.IsDir() || dir.Mode().Perm() != 0700 {
		return nil, nil, errors.New("control socket requires a private directory")
	}
	lock, err := os.OpenFile(path+".lock", os.O_RDWR|os.O_CREATE, 0600)
	if err != nil {
		return nil, nil, err
	}
	listener, err := func() (net.Listener, error) {
		if err := syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
			return nil, err
		}
		if info, err := os.Lstat(path); err == nil {
			if info.Mode()&os.ModeSocket == 0 {
				return nil, errors.New("control path is not a socket")
			}
			if err := os.Remove(path); err != nil {
				return nil, err
			}
		} else if !errors.Is(err, os.ErrNotExist) {
			return nil, err
		}
		listener, err := net.Listen("unix", path)
		if err != nil {
			return nil, err
		}
		if err := os.Chmod(path, 0600); err != nil {
			listener.Close()
			return nil, err
		}
		return listener, nil
	}()
	if err != nil {
		lock.Close()
		return nil, nil, err
	}
	return listener, lock, nil
}

func run() error {
	control := flag.String("socket", "/run/f50pro-web-phone/control.sock", "Root-only control socket for rpcd")
	lan := flag.String("lan", "br-lan", "LAN interface for ICE")
	port := flag.Int("media-port", 8444, "UDP port for WebRTC")
	helpers := flag.String("helpers", "/usr/libexec/f50pro-web-phone", "Directory containing the Python helpers")
	history := flag.String("history", "/etc/f50pro-web-phone/history.json", "Persistent call history file")
	flag.Parse()
	device, err := net.InterfaceByName(*lan)
	if err != nil {
		return err
	}
	addresses, err := device.Addrs()
	if err != nil {
		return err
	}
	var ip net.IP
	for _, address := range addresses {
		if candidate, _, err := net.ParseCIDR(address.String()); err == nil && candidate.To4() != nil {
			ip = candidate.To4()
			break
		}
	}
	if ip == nil || *port < 1 || *port > 65535 {
		return errors.New("a LAN IPv4 address and valid media port are required")
	}
	api, mux, err := rtcAPI(ip, *port)
	if err != nil {
		return err
	}
	defer mux.Close()
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	// The directory is created with mode 0700 by the init script.
	listener, owner, err := controlListener(*control)
	if err != nil {
		return err
	}
	defer owner.Close()
	defer listener.Close()
	p := &phone{ctx: ctx, api: api, helpers: *helpers, history: loadJournal(*history)}
	go p.watchModem("/run/unisoc-call-notify/snapshots.sock")
	server := &http.Server{Handler: http.HandlerFunc(p.handle),
		ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second,
		WriteTimeout: 75 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 16384}
	go func() {
		<-ctx.Done()
		_ = server.Close()
	}()
	log.Printf("LuCI phone control %s, media %s:%d", *control, ip, *port)
	err = server.Serve(listener)
	if errors.Is(err, http.ErrServerClosed) {
		p.mu.Lock()
		s := p.current
		p.mu.Unlock()
		if s != nil {
			p.disconnect(s)
		}
		return nil
	}
	return fmt.Errorf("web server: %w", err)
}

func main() {
	if err := run(); err != nil {
		log.Fatal(err)
	}
}
