package main

import "testing"

func TestValidAndroidVersion(t *testing.T) {
	for v, want := range map[string]bool{
		"": true, "15": true, "8.1": true, "4.4.2": true,
		"OS9": false, "abc": false, "15a": false, "１５": false, "8.": false, ".1": false, " 15": false, "15\n": false,
	} {
		if got := validAndroidVersion(v); got != want {
			t.Errorf("validAndroidVersion(%q)=%v, want %v", v, got, want)
		}
	}
}
