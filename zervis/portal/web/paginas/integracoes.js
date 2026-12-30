import { PAGINAS } from "../painel.js";
import "./conectores.js";

// Workspace Integrações: abre Conectores MCP por padrão e navega por abas para Apps e Skills.
PAGINAS.integracoes = async () => PAGINAS.conectores();
