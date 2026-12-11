import os
import tempfile

# Ambiente isolado para os testes: sem Claude, sem publicar de verdade
os.environ["DIR_DADOS"] = tempfile.mkdtemp(prefix="e10post_teste_")
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["MODO_TESTE"] = "1"
os.environ["APROVACAO_MANUAL"] = "1"
os.environ["PAINEL_SENHA"] = "teste"
os.environ["SEM_AGENDADOR"] = "1"
os.environ["URL_PUBLICA"] = "https://exemplo.com"
