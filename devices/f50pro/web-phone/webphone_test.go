package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/pion/webrtc/v4"
	"github.com/pion/webrtc/v4/pkg/media"
)

func TestWebRTCConfirmedMediaAndAuth(t *testing.T) {
	api, mux, err := rtcAPI(net.IPv4(127, 0, 0, 1), 0)
	if err != nil {
		t.Fatal(err)
	}
	defer mux.Close()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	p := &phone{ctx: ctx, api: api}
	owner := strings.Repeat("a", 32)
	httpServer := httptest.NewTLSServer(http.HandlerFunc(p.handle))
	defer httpServer.Close()
	client := httpServer.Client()

	res, err := client.Get(httpServer.URL + "/api/state")
	if err != nil {
		t.Fatal(err)
	}
	res.Body.Close()
	if res.StatusCode != http.StatusUnauthorized {
		t.Fatalf("unauthenticated status: %d", res.StatusCode)
	}

	clientAPI, clientMux, err := rtcAPI(net.IPv4(127, 0, 0, 1), 0)
	if err != nil {
		t.Fatal(err)
	}
	defer clientMux.Close()
	peer, err := clientAPI.NewPeerConnection(webrtc.Configuration{})
	if err != nil {
		t.Fatal(err)
	}
	defer peer.Close()
	send, err := webrtc.NewTrackLocalStaticSample(pcmu, "client", "test")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = peer.AddTrack(send); err != nil {
		t.Fatal(err)
	}
	fromServer := make(chan []byte, 1)
	peer.OnTrack(func(track *webrtc.TrackRemote, _ *webrtc.RTPReceiver) {
		if pkt, _, err := track.ReadRTP(); err == nil {
			fromServer <- pkt.Payload
		}
	})
	gather := webrtc.GatheringCompletePromise(peer)
	offer, err := peer.CreateOffer(nil)
	if err != nil {
		t.Fatal(err)
	}
	if err = peer.SetLocalDescription(offer); err != nil {
		t.Fatal(err)
	}
	select {
	case <-gather:
	case <-time.After(5 * time.Second):
		t.Fatal("failed to gather local candidates")
	}
	payload, err := json.Marshal(map[string]any{"offer": peer.LocalDescription()})
	if err != nil {
		t.Fatal(err)
	}
	req, err := http.NewRequest("POST", httpServer.URL+"/api/connect", bytes.NewReader(payload))
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("X-LuCI-Session", owner)
	res, err = client.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(res.Body)
		t.Fatalf("connection status: %d: %s", res.StatusCode, body)
	}
	var answer struct {
		Session string
		Answer  webrtc.SessionDescription
	}
	if err = json.NewDecoder(res.Body).Decode(&answer); err != nil {
		t.Fatal(err)
	}
	if err = peer.SetRemoteDescription(answer.Answer); err != nil {
		t.Fatal(err)
	}

	p.mu.Lock()
	trial := p.current
	p.mu.Unlock()
	if trial == nil || trial.id != answer.Session {
		t.Fatal("missing session")
	}
	defer p.disconnect(trial)

	deadline := time.Now().Add(5 * time.Second)
	for peer.ConnectionState() != webrtc.PeerConnectionStateConnected ||
		trial.pc.ConnectionState() != webrtc.PeerConnectionStateConnected {
		if time.Now().After(deadline) {
			t.Fatal("ICE and DTLS failed to establish")
		}
		time.Sleep(20 * time.Millisecond)
	}
	for identity, expected := range map[string]bool{owner: true, strings.Repeat("b", 32): false} {
		req, err := http.NewRequest("GET", httpServer.URL+"/api/state", nil)
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("X-LuCI-Session", identity)
		req.Header.Set("X-Phone-Session", trial.id)
		reply, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		var status struct{ Connected bool }
		err = json.NewDecoder(reply.Body).Decode(&status)
		reply.Body.Close()
		if err != nil || status.Connected != expected {
			t.Fatalf("unexpected session ownership: %v (%v)", status, err)
		}
	}
	frame := bytes.Repeat([]byte{0xf0}, frameSamples)
	sample := media.Sample{Data: frame, Duration: frameDuration}
	if err := trial.track.WriteSample(sample); err != nil {
		t.Fatal(err)
	}
	if err := send.WriteSample(sample); err != nil {
		t.Fatal(err)
	}
	select {
	case actual := <-fromServer:
		if !bytes.Equal(actual, frame) {
			t.Fatal("invalid downlink audio")
		}
	case <-time.After(3 * time.Second):
		t.Fatal("no downlink audio")
	}
	select {
	case actual := <-trial.input:
		if len(actual.pcm) != pcmBytes || bytes.Equal(actual.pcm, make([]byte, pcmBytes)) {
			t.Fatal("invalid decoded uplink audio")
		}
	case <-time.After(3 * time.Second):
		t.Fatal("no uplink audio")
	}
}
