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
os.environ["VOZ_PROVEDOR"] = "desligado"

import shutil

import pytest


@pytest.fixture(autouse=True)
def configuracao_de_fabrica():
    """Cada teste começa com a configuração padrão (sem alterações do painel)."""
    from e10post.config import DIR_ASSETS_USUARIO, DIR_CONFIG_USUARIO
    for d in (DIR_CONFIG_USUARIO, DIR_ASSETS_USUARIO):
        shutil.rmtree(d, ignore_errors=True)
    yield
