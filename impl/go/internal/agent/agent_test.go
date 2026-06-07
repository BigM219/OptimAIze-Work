// Contract tests for the agent package: action parser + scripted sequence.
package agent

import (
	"strings"
	"testing"
)

func TestParseFencedJSON(t *testing.T) {
	call := ParseAction("Here:\n```json\n{\"thought\":\"x\",\"tool\":\"list_files\",\"args\":{\"path\":\"src\"}}\n```")
	if call == nil {
		t.Fatal("expected a parsed action")
	}
	if call.Tool != "list_files" || call.Args["path"] != "src" {
		t.Fatalf("unexpected parse: %+v", call)
	}
}

func TestParseBareJSON(t *testing.T) {
	call := ParseAction(`{"thought":"x","tool":"list_files","args":{"path":"src"}}`)
	if call == nil || call.Tool != "list_files" || call.Args["path"] != "src" {
		t.Fatalf("unexpected parse: %+v", call)
	}
}

func TestParseNoAction(t *testing.T) {
	if ParseAction("no json here") != nil {
		t.Fatal("expected nil for non-JSON text")
	}
}

func TestScriptedActions(t *testing.T) {
	actions := ScriptedActions("make a video")
	if actions[0].Tool != "run_command" {
		t.Fatalf("first action should be run_command, got %s", actions[0].Tool)
	}
	hasRender := false
	for _, a := range actions {
		if a.Tool == "run_command" {
			if cmd, ok := a.Args["command"].(string); ok && strings.Contains(cmd, "remotion render") {
				hasRender = true
			}
		}
	}
	if !hasRender {
		t.Fatal("expected a remotion render command")
	}
	if actions[len(actions)-1].Tool != "finish" {
		t.Fatal("last action should be finish")
	}
}
