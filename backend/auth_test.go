package main

import (
	"net/http"
	"testing"

	"github.com/labstack/echo/v4"
)

func TestActivityNamesAndTokenRoutes(t *testing.T) {
	e := echo.New()
	(&server{}).routes(e)
	routes := map[string]bool{}
	for _, r := range e.Routes() {
		key := r.Method + " " + r.Path
		routes[key] = true
		if r.Method != http.MethodGet && activityNames[key] == "" {
			t.Errorf("activityNames に %s がありません", key)
		}
	}
	for key := range activityNames {
		if !routes[key] {
			t.Errorf("activityNames の %s は存在しないAPIです", key)
		}
	}
	for key := range tokenRoutes {
		if !routes[key] {
			t.Errorf("tokenRoutes の %s は存在しないAPIです", key)
		}
	}
}

func TestActor(t *testing.T) {
	c := echo.New().NewContext(nil, nil)
	c.Set(principalKey, &principal{UserID: 1, Name: "naga", Role: roleMember})
	if got := actor(c, "someone else"); got != "naga" {
		t.Errorf("a user could claim another name: %q", got)
	}
	c.Set(principalKey, &principal{TokenID: 1, Name: "CI", Role: roleToken})
	for claimed, want := range map[string]string{"": "CI", "CI": "CI", "Claude Code": "CI（Claude Code）"} {
		if got := actor(c, claimed); got != want {
			t.Errorf("actor(%q)=%q, want %q", claimed, got, want)
		}
	}
}
