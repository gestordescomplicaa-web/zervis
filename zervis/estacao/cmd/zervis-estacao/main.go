// zervis-estacao: executável portátil para conectar seu computador a um Zérvis numa VPS (ADR 0162).
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"syscall"

	"zervis-estacao/internal/cliente"
	"zervis-estacao/internal/driver"
)

const uso = `Uso:
  zervis-estacao [--temporario] [--nome "Meu PC"] <url-da-vps> <codigo-de-8-letras>
  zervis-estacao                                  (reconecta usando o pareamento salvo)

Opções:
  --temporario   Não grava nenhum arquivo no disco; ao fechar (Ctrl+C), some do PC.
  --nome         Nome exibido para este computador na tela Controle do PC.
`

func main() {
	log.SetFlags(log.Ltime)
	temporario := flag.Bool("temporario", false, "modo efêmero: não grava nada em disco")
	nome := flag.String("nome", "", "nome deste computador no painel")
	flag.Usage = func() { fmt.Fprint(os.Stderr, uso) }
	flag.Parse()

	ctx, cancelar := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancelar()

	caminhoCfg, err := cliente.CaminhoConfig()
	if err != nil {
		log.Fatalf("Não consegui localizar a pasta de configuração: %v", err)
	}

	var cfg cliente.Config
	args := flag.Args()
	switch len(args) {
	case 0:
		cfg, err = cliente.CarregarConfig(caminhoCfg)
		if err != nil {
			fmt.Fprint(os.Stderr, uso)
			log.Fatalf("Nenhum pareamento salvo (%v). Informe o endereço da VPS e o código.", err)
		}
	case 2:
		cfg, err = cliente.Parear(ctx, args[0], args[1], *nome, *temporario)
		if err != nil {
			log.Fatalf("Erro no pareamento: %v", err)
		}
		if err := cliente.SalvarConfig(caminhoCfg, cfg); err != nil {
			log.Printf("Aviso: não consegui salvar o pareamento (%v); seguindo só nesta sessão.", err)
		}
	default:
		fmt.Fprint(os.Stderr, uso)
		os.Exit(2)
	}

	drv := driver.Novo()
	if err := cliente.Executar(ctx, cfg, drv); err != nil {
		log.Fatalf("Estação encerrada: %v", err)
	}
	log.Println("Estação encerrada com segurança.")
}
