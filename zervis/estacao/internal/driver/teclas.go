package driver

import (
	"encoding/json"
	"net/url"
	"regexp"
	"strings"
)

// vkWindows traduz nomes amigáveis de tecla para Virtual-Key codes Win32 (VK_*).
func vkWindows(nome string) (uint16, bool) {
	n := strings.ToLower(strings.TrimSpace(nome))
	if n == "" {
		return 0, false
	}
	mapa := map[string]uint16{
		"backspace": 0x08, "back": 0x08,
		"tab":    0x09,
		"return": 0x0D, "enter": 0x0D,
		"shift": 0x10, "lshift": 0xA0, "rshift": 0xA1,
		"ctrl": 0x11, "control": 0x11, "lctrl": 0xA2, "rctrl": 0xA3,
		"alt": 0x12, "option": 0x12, "menu": 0x12,
		"pause": 0x13, "capslock": 0x14,
		"esc": 0x1B, "escape": 0x1B,
		"space": 0x20, "espaco": 0x20,
		"pageup": 0x21, "prior": 0x21, "pgup": 0x21,
		"pagedown": 0x22, "next": 0x22, "pgdn": 0x22,
		"end": 0x23, "home": 0x24,
		"left": 0x25, "esquerda": 0x25,
		"up": 0x26, "cima": 0x26,
		"right": 0x27, "direita": 0x27,
		"down": 0x28, "baixo": 0x28,
		"printscreen": 0x2C, "insert": 0x2D,
		"delete": 0x2E, "del": 0x2E,
		"super": 0x5B, "win": 0x5B, "meta": 0x5B, "cmd": 0x5B, "command": 0x5B, "logo": 0x5B,
		"f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73,
		"f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77,
		"f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
		";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF,
		"`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
	}
	if vk, ok := mapa[n]; ok {
		return vk, true
	}
	if len(n) == 1 {
		c := n[0]
		if c >= 'a' && c <= 'z' {
			return uint16(c - 'a' + 'A'), true
		}
		if c >= '0' && c <= '9' {
			return uint16(c), true
		}
	}
	return 0, false
}

// modWindows retorna o Virtual-Key do modificador Win32.
func modWindows(nome string) (uint16, bool) {
	switch strings.ToLower(strings.TrimSpace(nome)) {
	case "ctrl", "control":
		return 0x11, true
	case "alt", "option", "menu":
		return 0x12, true
	case "shift":
		return 0x10, true
	case "super", "win", "meta", "cmd", "command", "logo":
		return 0x5B, true
	default:
		return 0, false
	}
}

// codigoTeclaMac traduz nomes amigáveis para CGKeyCode (macOS Carbon/CoreGraphics, layout US).
func codigoTeclaMac(nome string) (int, bool) {
	n := strings.ToLower(strings.TrimSpace(nome))
	if n == "" {
		return 0, false
	}
	mapa := map[string]int{
		"a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
		"b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
		"1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26,
		"-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35,
		"return": 36, "enter": 36,
		"l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45,
		"m": 46, ".": 47,
		"tab": 48, "space": 49, "espaco": 49, "`": 50,
		"backspace": 51, "back": 51,
		"escape": 53, "esc": 53,
		"f5": 96, "f6": 97, "f7": 98, "f3": 99, "f8": 100, "f9": 101,
		"f11": 103, "f10": 109, "f12": 111,
		"home": 115, "pageup": 116, "pgup": 116, "prior": 116,
		"delete": 117, "del": 117, "f4": 118, "end": 119, "f2": 120,
		"pagedown": 121, "pgdn": 121, "next": 121, "f1": 122,
		"left": 123, "esquerda": 123,
		"right": 124, "direita": 124,
		"down": 125, "baixo": 125,
		"up": 126, "cima": 126,
	}
	cod, ok := mapa[n]
	return cod, ok
}

// modFlagMac converte nomes de modificadores para máscaras CGEventFlags do CoreGraphics.
func modFlagMac(nome string) (uint64, bool) {
	switch strings.ToLower(strings.TrimSpace(nome)) {
	case "super", "cmd", "command", "meta", "logo":
		return 0x100000, true // kCGEventFlagMaskCommand
	case "shift":
		return 0x20000, true // kCGEventFlagMaskShift
	case "ctrl", "control":
		return 0x40000, true // kCGEventFlagMaskControl
	case "alt", "option":
		return 0x80000, true // kCGEventFlagMaskAlternate
	default:
		return 0, false
	}
}

// parseJanelasMacJSON interpreta o JSON retornado pelo script JXA de janelas do macOS.
func parseJanelasMacJSON(raw string) ([]Janela, error) {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return nil, nil
	}
	var lista []Janela
	if err := json.Unmarshal([]byte(raw), &lista); err != nil {
		return nil, err
	}
	return lista, nil
}

var reFileURI = regexp.MustCompile(`file://[^\s'",)>]+`)

// extrairURIPortal extrai o caminho local de uma resposta do XDG Desktop Portal Screenshot.
func extrairURIPortal(saida string) (string, bool) {
	m := reFileURI.FindString(saida)
	if m == "" {
		return "", false
	}
	u, err := url.Parse(m)
	if err != nil || u.Path == "" {
		return "", false
	}
	return u.Path, true
}
