package seguranca

import (
	"os"
	"path/filepath"
	"testing"
)

func TestCatalogoEJanelasSensiveis(t *testing.T) {
	if !AcaoPermitida("clicar") || !AcaoPermitida("capturar_tela_bytes") {
		t.Fatal("ações legítimas deveriam ser permitidas")
	}
	if AcaoPermitida("executar_shell") || AcaoPermitida("bash") {
		t.Fatal("ações fora do catálogo deveriam ser bloqueadas")
	}
	if !JanelaSensivel("1Password", "Cofre") {
		t.Fatal("1Password deveria ser bloqueado")
	}
	if !JanelaSensivel("firefox", "Internet Banking — Pix") {
		t.Fatal("título bancário deveria ser bloqueado")
	}
	if JanelaSensivel("kdenlive", "Projeto vídeo final") {
		t.Fatal("Kdenlive não deveria ser bloqueado")
	}
	if !AtalhoProibido([]string{"Ctrl", "Alt", "Delete"}) || !AtalhoProibido([]string{"alt", "f4"}) {
		t.Fatal("atalhos destrutivos deveriam ser bloqueados")
	}
	if AtalhoProibido([]string{"ctrl", "c"}) {
		t.Fatal("ctrl+c deveria ser permitido")
	}
}

func TestListarArquivosRecentesFailClosed(t *testing.T) {
	base := t.TempDir()
	videos := filepath.Join(base, "Videos")
	if err := os.MkdirAll(videos, 0o700); err != nil {
		t.Fatal(err)
	}
	for _, nome := range []string{"edicao.mp4", "minha_senha.mp4", ".oculto.mp4", "segredo.kdbx"} {
		if err := os.WriteFile(filepath.Join(videos, nome), []byte("dados"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	lista := ListarArquivosRecentes(base, "videos", "video", 10)
	if len(lista) != 1 || lista[0].Nome != "edicao.mp4" {
		t.Fatalf("esperado apenas edicao.mp4, obtido: %+v", lista)
	}
}
