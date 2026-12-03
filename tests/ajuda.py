"""Ajuda dos testes: como todas as telas pedem login, os testes usam um cliente já logado."""
from app import app


def cliente_logado(usuario="admin"):
    cliente = app.test_client()
    with cliente.session_transaction() as sessao:
        sessao["usuario"] = usuario
    return cliente
