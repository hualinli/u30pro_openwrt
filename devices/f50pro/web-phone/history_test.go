package main

import (
	"context"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestSharedSnapshotsRecordMissedCall(t *testing.T) {
	// Keep the path short enough for a Unix socket on macOS as well as Linux.
	dir, err := os.MkdirTemp("/tmp", "phone-watch-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(dir) })
	path := filepath.Join(dir, "snapshots.sock")
	listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: path, Net: "unix"})
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	_ = listener.SetDeadline(time.Now().Add(3 * time.Second))
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	p := &phone{ctx: ctx, history: loadJournal(filepath.Join(dir, "history.json"))}
	go func() {
		defer close(done)
		p.watchModem(path)
	}()
	defer func() {
		cancel()
		<-done
	}()
	conn, err := listener.AcceptUnix()
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	_ = conn.SetWriteDeadline(time.Now().Add(3 * time.Second))
	source := 3
	encoder := json.NewEncoder(conn)
	ring := modemState{
		Sources: [2]*int{nil, &source},
		Sims: [2][]call{nil, {{Key: "1:1", Slot: 1, Direction: "incoming",
			State: "ringing-in", Number: "+12345"}}},
	}
	if err := encoder.Encode(ring); err != nil {
		t.Fatal(err)
	}
	ring.Sims[1] = []call{}
	if err := encoder.Encode(ring); err != nil {
		t.Fatal(err)
	}
	deadline := time.Now().Add(3 * time.Second)
	for time.Now().Before(deadline) {
		p.mu.Lock()
		entries := append([]historyEntry(nil), p.history.entries...)
		p.mu.Unlock()
		if len(entries) == 1 {
			entry := entries[0]
			if entry.Kind != "missed" || entry.Number != "+12345" ||
				entry.Source == nil || *entry.Source != 3 {
				t.Fatalf("incorrect missed call: %+v", entry)
			}
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatal("the shared stream did not produce a missed-call record")
}

func TestDialFormatsAndPhysicalCard(t *testing.T) {
	for _, input := range []string{"13800138000", "138 0013 8000", "+8613800138000", "8613800138000", "008613800138000"} {
		if got := modemNumber(input); got != "+8613800138000" {
			t.Errorf("dial %q became %q", input, got)
		}
	}
	for _, input := range []string{"01012345678", "+442079460018", "10000"} {
		if got := modemNumber(input); got != input {
			t.Errorf("dial %q changed to %q", input, got)
		}
	}
	if dialNumber.MatchString(modemNumber("*#123#")) {
		t.Fatal("supplementary service code accepted as a voice number")
	}
	external1, external2, internal1 := 4, 3, 0
	sources := [2]*int{&external2, &external1}
	if physicalSlot(sources, &external1) != 1 || physicalSlot(sources, &external2) != 0 ||
		physicalSlot(sources, &internal1) != -1 || physicalSlot(sources, nil) != -1 {
		t.Fatal("hardware card selection was confused with the logical slot")
	}
}

func TestCallHistory(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state", "history.json")
	book := loadJournal(path)
	start := time.Date(2026, 12, 1, 12, 0, 0, 0, time.UTC)
	card := 4
	in := call{Key: "1:3", Slot: 1, Source: &card, State: "ringing-in",
		Direction: "incoming", Number: "+8613800138000"}
	book.observe([2][]call{nil, {in}}, start)
	book.observe([2][]call{}, start.Add(time.Second))
	if len(book.entries) != 0 {
		t.Fatal("a temporarily unavailable modem ended a call")
	}
	book.observe([2][]call{nil, {}}, start.Add(3*time.Second))
	if len(book.entries) != 1 || book.entries[0].Kind != "missed" ||
		book.entries[0].Number != "13800138000" || *book.entries[0].Source != 4 {
		t.Fatalf("wrong missed-call history: %+v", book.entries)
	}

	in.State = "active"
	book.observe([2][]call{nil, {in}}, start.Add(4*time.Second))
	book.observe([2][]call{nil, {}}, start.Add(14*time.Second))
	again := loadJournal(path)
	if len(again.entries) != 2 || again.entries[0].Kind != "incoming" ||
		!again.entries[0].Answered || again.entries[0].Seconds != 10 || *again.entries[0].Source != 4 {
		t.Fatalf("answered call was not saved correctly: %+v", again.entries)
	}
	out := call{Key: "0:1", Slot: 0, Source: &card, State: "dialing", Direction: "outgoing", Number: "10000"}
	book.observe([2][]call{{out}, nil}, start.Add(16*time.Second))
	book.observe([2][]call{{}, nil}, start.Add(18*time.Second))
	if top := loadJournal(path).entries[0]; top.Kind != "outgoing" || top.Answered || top.Number != "10000" {
		t.Fatalf("outgoing call incorrectly recorded: %+v", top)
	}
	info, err := os.Stat(path)
	if err != nil || info.Mode().Perm() != 0600 {
		t.Fatal("call history file permission is not private")
	}
}
