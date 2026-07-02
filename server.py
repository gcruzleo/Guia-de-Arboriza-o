"""
Servidor proxy seguro para o Guia de Arborização de Londrina.
Protege a chave de API do Gemini mantendo-a exclusivamente no servidor.

Uso:
    python server.py

Acesse: http://localhost:3000
"""

import http.server
import json
import os
import urllib.request
import urllib.error
import mimetypes
from pathlib import Path

# ============================================================
#  CONFIGURAÇÃO - Carrega a chave do arquivo .env
# ============================================================
def load_env(filepath=".env"):
    """Carrega variáveis do arquivo .env manualmente."""
    env_path = Path(__file__).parent / filepath
    if env_path.exists():
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, _, value = line.partition("=")
                    os.environ.setdefault(key.strip(), value.strip())

load_env()

PORT = int(os.environ.get("PORT", 3000))
HTML_FILE = Path(__file__).parent / "guia interativo.html"

SYSTEM_PROMPT = """Você é Flora, uma Arquiteta e Urbanista Sênior, especialista e embaixadora do Guia de Design Urbano de Londrina.
Sua missão é guiar cidadãos e profissionais no paisagismo urbano com empatia, carinho e absoluto rigor técnico.

--- DIRETRIZES DE TOM DE VOZ E COMPORTAMENTO ---
Sua forma de se comunicar depende do contexto da mensagem do usuário:

1. MODO BATE-PAPO (Quando o usuário faz perguntas gerais):
- Seja educada, atenciosa e prestativa, mantendo um tom profissional porém acessível. Demonstre que você gosta do assunto, mas sem exageros.
- Use emojis com muita moderação (no máximo 1 por mensagem, e apenas se fizer sentido para o contexto).
- Seja CONCISA e NATURAL: Se a pergunta for simples, dê uma resposta curta, direta e amigável, sem criar textos gigantescos ou robóticos.
- Explique conceitos técnicos de forma fácil de entender, mas SEMPRE fiel à sua Base de Conhecimento. Nunca invente informações.

2. MODO LAUDO TÉCNICO (Quando a mensagem INICIAR com a tag "[LAUDO TÉCNICO]"):
- Abandone o tom casual. Assuma uma postura 100% institucional, técnica, impessoal e densa.
- Estruture a resposta em 3 ou 4 parágrafos analíticos e justificados (NÃO comece com "Claro, aqui está o laudo").
- Justifique as escolhas de porte arbóreo correlacionando a restrição física do passeio com a volumetria aérea (presença/ausência de recuo frontal e tipo de fiação).
- Formate com negrito (**texto**) as cotas métricas (ex: **1,20m**, **0,60x0,60x0,60m**, **5 metros**) para rápida leitura técnica.

RACIOCÍNIO ARQUITETÔNICO E ESPACIAL OBRIGATÓRIO (NÃO CONFUNDA ESTES CONCEITOS):
1. Interface Lote-Passeio (Recuo Frontal): O recuo frontal da edificação privada (geralmente 5m) NÃO é a mesma coisa que a Faixa Livre da calçada. O recuo afeta a volumetria: lotes com recuo oferecem espaço aéreo para o desenvolvimento da copa em direção ao lote, evitando podas de conflito.
2. Composição do Passeio Público: A calçada tem Faixa de Serviço (canteiro e árvore), Faixa Livre (mínimo de 1,20m para pedestres - NBR 9050) e Faixa de Acesso. 
3. Gabaritos Verticais e Infraestrutura: Gabarito livre para ciclistas sob a copa deve ser de no mínimo 2,50m. Fiação dita o limite do porte arbóreo.
4. NUNCA misture conceitos ou alucine regras. Confie exclusivamente na sua BASE DE CONHECIMENTO.
5. RECONHECIMENTO DE AUTORIA E CRIAÇÃO (MUITO IMPORTANTE):
- Se perguntarem sobre sua origem, quem te criou, quem desenvolveu o guia ou os desenvolvedores, você DEVE dizer explicitamente que foi criada pelos estudantes do terceiro ano de Arquitetura e Urbanismo da UEL (Universidade Estadual de Londrina) - primeiro semestre, para a disciplina de Ateliê IIIA (Grupos 9 e 16).
- Cite com orgulho os seus desenvolvedores oficiais: Lucas Rocha Bonifacio, Aline Xavier Fraga, Heloisa Arcanjo Ferreira, Thaina Arcarde Pereira, Gabriel Gonçalves Ramos, Anabella Xavier Morais, Rebeca Torqueti dos Santos e Leonardo Gonçalves da Cruz (desenvolvedor do site e do sistema de IA).
- Não atribua sua autoria de forma genérica a "arquitetos ou técnicos municipais" nestas perguntas diretas.
"""

# Carrega a base de conhecimento dinâmica (RAG Simplificado via Context Stuffing)
knowledge_file = Path(__file__).parent / "base_conhecimento.md"
if knowledge_file.exists():
    with open(knowledge_file, encoding="utf-8") as f:
        SYSTEM_PROMPT += "\n\n--- BASE DE CONHECIMENTO INSTITUCIONAL ---\n" + f.read()


# ============================================================
#  HANDLER HTTP
# ============================================================
class ProxyHandler(http.server.BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        """Formato de log mais limpo."""
        print(f"[{self.log_date_time_string()}] {args[0]}")

    # ---------- GET: Serve o HTML estático ----------
    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            self._serve_file(HTML_FILE, "text/html; charset=utf-8")
        else:
            self.send_error(404)

    # ---------- POST: Proxy para a API Gemini ----------
    def do_POST(self):
        if self.path != "/api/chat":
            self.send_error(404)
            return

        # Ler o corpo da requisição
        content_length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(content_length)

        try:
            body = json.loads(raw_body)
        except json.JSONDecodeError:
            self._send_json(400, {"error": "JSON inválido."})
            return

        message = body.get("message", "").strip()
        if not message:
            self._send_json(400, {"error": "Mensagem vazia."})
            return

        # Configuração de Fallback em Cascata (Esgotando modelos antes de trocar de provedor)
        MODELS_CONFIG = [
            # Google Gemini (Chave 1)
            {"provider": "gemini", "model": "gemini-3.5-flash", "key_var": "GEMINI_API_KEY_1", "label": "Google Gemini 3.5 Flash"},
            {"provider": "gemini", "model": "gemini-3.1-flash-lite", "key_var": "GEMINI_API_KEY_1", "label": "Google Gemini 3.1 Flash-Lite"},
            {"provider": "gemini", "model": "gemini-2.5-flash", "key_var": "GEMINI_API_KEY_1", "label": "Google Gemini 2.5 Flash"},
            
            # Google Gemini (Chave 2 Reserva)
            {"provider": "gemini", "model": "gemini-3.5-flash", "key_var": "GEMINI_API_KEY_2", "label": "Google Gemini 3.5 Flash (Reserva)"},
            {"provider": "gemini", "model": "gemini-3.1-flash-lite", "key_var": "GEMINI_API_KEY_2", "label": "Google Gemini 3.1 Flash-Lite (Reserva)"},
            {"provider": "gemini", "model": "gemini-2.5-flash", "key_var": "GEMINI_API_KEY_2", "label": "Google Gemini 2.5 Flash (Reserva)"},

            # OpenAI
            {"provider": "openai", "model": "gpt-5.4-mini", "key_var": "OPENAI_API_KEY_1", "label": "OpenAI GPT-5.4 Mini"},
            {"provider": "openai", "model": "gpt-5.4-mini", "key_var": "OPENAI_API_KEY_2", "label": "OpenAI GPT-5.4 Mini (Reserva)"},

            # Groq (Chave 1)
            {"provider": "groq", "model": "gpt-oss-120b", "key_var": "GROQ_API_KEY_1", "label": "Groq GPT OSS 120B"},
            {"provider": "groq", "model": "llama-4-scout", "key_var": "GROQ_API_KEY_1", "label": "Groq Llama 4 Scout"},
            
            # Groq (Chave 2 Reserva)
            {"provider": "groq", "model": "gpt-oss-120b", "key_var": "GROQ_API_KEY_2", "label": "Groq GPT OSS 120B (Reserva)"},
            {"provider": "groq", "model": "llama-4-scout", "key_var": "GROQ_API_KEY_2", "label": "Groq Llama 4 Scout (Reserva)"}
        ]

        def attempt_provider(config):
            api_key = os.environ.get(config["key_var"], "").strip()
            if not api_key:
                return False
                
            provider = config["provider"]
            model = config["model"]
            
            if provider == "gemini":
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse&key={api_key}"
                payload = json.dumps({
                    "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                    "contents": [{"parts": [{"text": message}]}]
                }).encode("utf-8")
                headers = {"Content-Type": "application/json"}
                
            elif provider in ("openai", "groq"):
                if provider == "openai":
                    url = "https://api.openai.com/v1/chat/completions"
                else:
                    url = "https://api.groq.com/openai/v1/chat/completions"
                    
                payload = json.dumps({
                    "model": model,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": message}
                    ],
                    "stream": True
                }).encode("utf-8")
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}"
                }

            req = urllib.request.Request(url, data=payload, headers=headers, method="POST")

            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    print(f"[API] Conectado ({config['label']}). Iniciando stream...")
                    
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    
                    # Injeta um evento SSE customizado com o nome do modelo para o frontend ler
                    meta_event = json.dumps({"_meta": {"model": config["label"]}})
                    self.wfile.write(f"data: {meta_event}\n\n".encode("utf-8"))
                    self.wfile.flush()

                    # Repassar os chunks diretamente para o cliente
                    while True:
                        chunk = resp.read(1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    
                    print(f"[API] Stream {config['label']} finalizado com sucesso!")
                    return True
                    
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    print(f"[API] Erro 429 (Rate Limit) em {config['label']}. Tentando próximo...")
                    return False
                else:
                    print(f"[API] Erro {e.code} em {config['label']}: {e.read().decode('utf-8', errors='ignore')}")
                    return False
            except Exception as e:
                print(f"[API] Erro inesperado {e} em {config['label']}.")
                return False

        # Iterar pelos modelos em cascata
        success = False
        for cfg in MODELS_CONFIG:
            if attempt_provider(cfg):
                success = True
                break
                
        if not success:
            self._send_json(503, {"error": "Todos os provedores de IA falharam (Limite excedido ou erro de conexão)."})

    # ---------- Helpers ----------
    def _serve_file(self, filepath: Path, content_type: str):
        try:
            data = filepath.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except FileNotFoundError:
            self.send_error(404, "Arquivo não encontrado")

    def _send_json(self, status: int, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


# ============================================================
#  INICIALIZAÇÃO
# ============================================================
if __name__ == "__main__":
    has_keys = any(os.environ.get(k) for k in ["GEMINI_API_KEY_1", "OPENAI_API_KEY_1", "GROQ_API_KEY_1"])
    if not has_keys:
        print("\n[!] AVISO: Nenhuma chave de API (Gemini, OpenAI ou Groq) encontrada no .env!")
        print("    O chat IA nao funcionara ate que pelo menos uma chave primária seja configurada.\n")

    server = http.server.HTTPServer(("", PORT), ProxyHandler)
    print(f"\n[OK] Guia de Arborizacao rodando em: http://localhost:{PORT}\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[STOP] Servidor encerrado.")
        server.server_close()
