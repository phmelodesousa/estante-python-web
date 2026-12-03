"""Regras de negócio que não dependem do banco."""
from datetime import timedelta

PRAZO_DIAS = 14
MAX_EMPRESTIMOS_ATIVOS = 3


def calcular_data_prevista(data_emprestimo):
    """Data prevista de devolução: data do empréstimo + prazo."""
    return data_emprestimo + timedelta(days=PRAZO_DIAS)
