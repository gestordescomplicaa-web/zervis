package driver

import (
	"bytes"
	"image"
	"image/color"
	"image/jpeg"
	"image/png"
	"testing"
)

func TestBGRAParaRGBAECodificarJPEG(t *testing.T) {
	// 2x2 BGRA: (B=10, G=20, R=200, A=0) deve virar RGBA (R=200, G=20, B=10, A=255)
	buf := []byte{
		10, 20, 200, 0, 10, 20, 200, 0,
		10, 20, 200, 0, 10, 20, 200, 0,
	}
	img := bgraParaRGBA(buf, 2, 2)
	c := img.RGBAAt(0, 0)
	if c.R != 200 || c.G != 20 || c.B != 10 || c.A != 255 {
		t.Fatalf("pixel inesperado: %+v", c)
	}
	jpg, err := codificarJPEG(img, 80)
	if err != nil || len(jpg) < 50 {
		t.Fatalf("falha ao codificar jpeg: len=%d err=%v", len(jpg), err)
	}
	dec, err := jpeg.Decode(bytes.NewReader(jpg))
	if err != nil {
		t.Fatalf("jpeg inválido: %v", err)
	}
	if dec.Bounds().Dx() != 2 || dec.Bounds().Dy() != 2 {
		t.Fatalf("dimensões inesperadas: %v", dec.Bounds())
	}
}

func TestConverterParaJPEGRetina2x(t *testing.T) {
	// Simula captura Retina 2x (400x200) para tela lógica 200x100.
	src := image.NewRGBA(image.Rect(0, 0, 400, 200))
	for y := 0; y < 200; y++ {
		for x := 0; x < 400; x++ {
			src.SetRGBA(x, y, color.RGBA{R: 40, G: 120, B: 220, A: 255})
		}
	}
	var pngBuf bytes.Buffer
	if err := png.Encode(&pngBuf, src); err != nil {
		t.Fatalf("png encode: %v", err)
	}
	out, err := converterParaJPEG(pngBuf.Bytes(), 200, 100, 75)
	if err != nil {
		t.Fatalf("converterParaJPEG: %v", err)
	}
	dec, err := jpeg.Decode(bytes.NewReader(out))
	if err != nil {
		t.Fatalf("decode jpeg: %v", err)
	}
	if dec.Bounds().Dx() != 200 || dec.Bounds().Dy() != 100 {
		t.Fatalf("esperava 200x100 após normalizar Retina 2x, veio %dx%d", dec.Bounds().Dx(), dec.Bounds().Dy())
	}
}

func TestMapeamentoTeclasWindows(t *testing.T) {
	casos := map[string]uint16{
		"enter": 0x0D, "return": 0x0D, "esc": 0x1B, "tab": 0x09,
		"backspace": 0x08, "delete": 0x2E, "left": 0x25, "up": 0x26,
		"f1": 0x70, "f12": 0x7B, "a": 'A', "z": 'Z', "5": '5',
	}
	for nome, esperado := range casos {
		got, ok := vkWindows(nome)
		if !ok || got != esperado {
			t.Errorf("vkWindows(%q) = (0x%x, %v), esperava 0x%x", nome, got, ok, esperado)
		}
	}
	if vk, ok := modWindows("ctrl"); !ok || vk != 0x11 {
		t.Errorf("modWindows(ctrl) inválido: 0x%x %v", vk, ok)
	}
	if vk, ok := modWindows("super"); !ok || vk != 0x5B {
		t.Errorf("modWindows(super) inválido: 0x%x %v", vk, ok)
	}
}

func TestMapeamentoTeclasMacEJanelasJSON(t *testing.T) {
	if cod, ok := codigoTeclaMac("enter"); !ok || cod != 36 {
		t.Errorf("codigoTeclaMac(enter) = (%d, %v)", cod, ok)
	}
	if cod, ok := codigoTeclaMac("escape"); !ok || cod != 53 {
		t.Errorf("codigoTeclaMac(escape) = (%d, %v)", cod, ok)
	}
	if cod, ok := codigoTeclaMac("left"); !ok || cod != 123 {
		t.Errorf("codigoTeclaMac(left) = (%d, %v)", cod, ok)
	}
	if f, ok := modFlagMac("cmd"); !ok || f != 0x100000 {
		t.Errorf("modFlagMac(cmd) = (0x%x, %v)", f, ok)
	}

	raw := `[{"id":"mac-1","app":"Safari","titulo":"Docs, Relatórios \"2026\"","x":10,"y":25,"largura":1200,"altura":800,"ativa":true}]`
	lista, err := parseJanelasMacJSON(raw)
	if err != nil || len(lista) != 1 {
		t.Fatalf("parseJanelasMacJSON falhou: len=%d err=%v", len(lista), err)
	}
	if lista[0].Titulo != `Docs, Relatórios "2026"` || !lista[0].Ativa || lista[0].Largura != 1200 {
		t.Errorf("janela macOS inesperada: %+v", lista[0])
	}
}

func TestExtrairURIPortal(t *testing.T) {
	saida := `(objectpath '/org/freedesktop/portal/desktop/request/1_2/t', {'uri': <'file:///tmp/Captura%202026.png'>})`
	caminho, ok := extrairURIPortal(saida)
	if !ok || caminho != "/tmp/Captura 2026.png" {
		t.Fatalf("extrairURIPortal = (%q, %v)", caminho, ok)
	}
	if _, ok := extrairURIPortal("sem uri"); ok {
		t.Fatal("não deveria extrair URI ausente")
	}
}
