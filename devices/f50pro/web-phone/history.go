package main

import (
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"time"
)

const historyLimit = 100

type historyEntry struct {
	Number   string    `json:"number"`
	Source   *int      `json:"source"`
	Kind     string    `json:"kind"`
	Started  time.Time `json:"started"`
	Ended    time.Time `json:"ended"`
	Answered bool      `json:"answered"`
	Seconds  int64     `json:"seconds"`
}

type trackedCall struct {
	row       call
	started   time.Time
	connected time.Time
}

type journal struct {
	path     string
	entries  []historyEntry
	live     [2]map[string]trackedCall
	revision uint64
	dirty    bool
	fault    bool
	badFile  bool
}

func loadJournal(path string) journal {
	j := journal{path: path, entries: []historyEntry{}}
	info, err := os.Stat(path)
	if errors.Is(err, os.ErrNotExist) {
		return j
	}
	var rows []historyEntry
	if err == nil && info.Mode().IsRegular() && info.Size() <= 128<<10 {
		var raw []byte
		raw, err = os.ReadFile(path)
		if err == nil {
			err = json.Unmarshal(raw, &rows)
			if err == nil && rows != nil && len(rows) <= historyLimit {
				j.entries = rows
				return j
			}
		}
	}
	j.fault, j.badFile = true, true
	log.Print("Call history could not be loaded; the existing file was retained")
	return j
}

// observe is fed solely by confirmed modem snapshots. A nil slot means the
// query was unavailable, so any calls on that slot remain unresolved.
func (j *journal) observe(sims [2][]call, now time.Time) {
	var completed []historyEntry
	for slot, rows := range sims {
		if rows == nil {
			continue
		}
		current := make(map[string]trackedCall, len(rows))
		for _, row := range rows {
			ongoing, ok := j.live[slot][row.Key]
			if ok && sameCall(ongoing.row, row) && !(ringing(row) && !ringing(ongoing.row)) {
				delete(j.live[slot], row.Key)
			} else {
				ongoing = trackedCall{started: now}
			}
			if row.Number == "" {
				row.Number = ongoing.row.Number
			}
			ongoing.row = row
			if (row.State == "active" || row.State == "held") && ongoing.connected.IsZero() {
				ongoing.connected = now
			}
			current[row.Key] = ongoing
		}
		for _, old := range j.live[slot] {
			completed = append(completed, old.finish(now))
		}
		j.live[slot] = current
	}
	if len(completed) != 0 {
		sort.Slice(completed, func(i, k int) bool { return completed[i].Started.After(completed[k].Started) })
		j.entries = append(completed, j.entries...)
		if len(j.entries) > historyLimit {
			j.entries = j.entries[:historyLimit]
		}
		j.revision++
		j.dirty = true
	}
	if !j.badFile && j.dirty {
		if err := j.save(); err != nil {
			if !j.fault {
				log.Printf("Call history could not be saved: %v", err)
			}
			j.fault = true
		} else {
			j.fault, j.dirty = false, false
		}
	}
}

func ringing(c call) bool {
	return c.State == "ringing-in" || c.State == "waiting"
}

func (c trackedCall) finish(now time.Time) historyEntry {
	kind := c.row.Direction
	answered := !c.connected.IsZero()
	var elapsed int64
	if answered {
		elapsed = max(0, int64(now.Sub(c.connected)/time.Second))
	} else if kind == "incoming" {
		kind = "missed"
	}
	return historyEntry{
		Number: phoneNumber(c.row.Number), Source: c.row.Source, Kind: kind,
		Started: c.started, Ended: now, Answered: answered, Seconds: elapsed,
	}
}

func (j *journal) save() error {
	if j.path == "" {
		return nil
	}
	dir := filepath.Dir(j.path)
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	file, err := os.CreateTemp(dir, ".history-*")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	defer file.Close()
	if err := json.NewEncoder(file).Encode(j.entries); err != nil {
		return err
	}
	if err := file.Sync(); err != nil {
		return err
	}
	if err := file.Close(); err != nil {
		return err
	}
	return os.Rename(file.Name(), j.path)
}

func (p *phone) showHistory(w http.ResponseWriter) {
	p.mu.Lock()
	defer p.mu.Unlock()
	r := map[string]any{"records": p.history.entries}
	if p.history.fault {
		r["warning"] = "通话记录暂时无法保存或读取。"
	}
	response(w, http.StatusOK, r)
}
