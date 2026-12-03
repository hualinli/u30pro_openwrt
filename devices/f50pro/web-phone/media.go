package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"time"

	"github.com/pion/webrtc/v4"
	"github.com/pion/webrtc/v4/pkg/media"
	"github.com/zaf/g711"
)

const (
	frameDuration = 20 * time.Millisecond
	frameSamples  = 160
	pcmBytes      = 2 * frameSamples
)

type voiceFrame struct {
	timestamp uint32
	pcm       []byte
}

func readVoice(s *session, track *webrtc.TrackRemote) {
	for {
		packet, _, err := track.ReadRTP()
		if err != nil {
			return
		}
		if len(packet.Payload) < frameSamples || len(packet.Payload) > 6*frameSamples ||
			len(packet.Payload)%frameSamples != 0 {
			continue
		}
		for i := 0; i < len(packet.Payload); i += frameSamples {
			frame := voiceFrame{packet.Timestamp + uint32(i), g711.DecodeUlaw(packet.Payload[i : i+frameSamples])}
			select {
			case s.input <- frame:
			default:
				// Preserve bounded latency in case the audio device is stalled.
			}
		}
	}
}

func (p *phone) updateMedia(s *session) {
	if s.call == nil || s.call.State != "active" || p.sims[s.call.Slot] == nil {
		if s.media != nil {
			s.media()
		}
		return
	}
	if s.media != nil || s.failure || s.ctx.Err() != nil {
		return
	}
	ctx, cancel := context.WithCancel(s.ctx)
	s.media = cancel
	s.playing = true
	go func() {
		err := bridgeAudio(ctx, s, p.helpers)
		p.mu.Lock()
		defer p.mu.Unlock()
		s.media = nil
		s.playing = false
		if ctx.Err() == nil {
			s.failure = true
			if err != nil {
				fmt.Fprintln(os.Stderr, "Audio bridge:", err)
			}
		} else if p.current == s && s.call != nil && s.call.State == "active" {
			p.updateMedia(s)
		}
	}()
}

func bridgeAudio(ctx context.Context, s *session, helpers string) error {
	cmd := exec.CommandContext(ctx, "python3", filepath.Join(helpers, "pcm-stream.py"))
	cmd.Cancel = func() error { return cmd.Process.Signal(syscall.SIGTERM) }
	cmd.WaitDelay = 4 * time.Second
	cmd.Stderr = os.Stderr
	input, err := cmd.StdinPipe()
	if err != nil {
		return err
	}
	output, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	if err = cmd.Start(); err != nil {
		return err
	}
	playCtx, stop := context.WithCancel(ctx)
	done := make(chan error, 1)
	go func() {
		done <- playVoice(playCtx, input, s.input)
		_ = input.Close()
	}()
	defer func() {
		stop()
		<-done
		_ = cmd.Wait()
	}()

	pcm := make([]byte, pcmBytes)
	for {
		if _, err := io.ReadFull(output, pcm); err != nil {
			return err
		}
		if err := s.track.WriteSample(media.Sample{Data: g711.EncodeUlaw(pcm), Duration: frameDuration}); err != nil {
			_ = cmd.Cancel()
			return err
		}
	}
}

func playVoice(ctx context.Context, sink io.Writer, input <-chan voiceFrame) error {
	ticker := time.NewTicker(frameDuration)
	defer ticker.Stop()
	pending := make(map[uint32][]byte, 8)
	var next uint32
	queued, misses := 0, 0
	var silence [pcmBytes]byte
	// Drop audio queued before the call became active.
	for i := 0; i < cap(input); i++ {
		select {
		case <-input:
		default:
			i = cap(input)
		}
	}
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-ticker.C:
		}
		for i := 0; i < cap(input); i++ {
			select {
			case f := <-input:
				if queued == 0 {
					next = f.timestamp
					queued = 3 // 60 ms to absorb jitter before audible playout.
				}
				if delta := int32(f.timestamp - next); delta >= 0 && delta < 8*frameSamples {
					pending[f.timestamp] = f.pcm
				}
			default:
				i = cap(input)
			}
		}
		frame := silence[:]
		if queued > 1 {
			queued--
		} else if queued == 1 {
			if pcm, ok := pending[next]; ok {
				frame = pcm
				delete(pending, next)
				misses = 0
			} else {
				misses++
			}
			next += frameSamples
			if misses >= 8 {
				clear(pending)
				queued, misses = 0, 0
			}
		}
		n, err := sink.Write(frame)
		if err != nil {
			return err
		}
		if n != len(frame) {
			return errors.New("short PCM write")
		}
	}
}
