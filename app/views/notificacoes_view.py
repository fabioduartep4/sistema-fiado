"""Lista de notificações do sininho (só Administrador).

Mostra o que os Funcionários fizeram à mão (ver
``app.services.notificacao_service``). As ainda não vistas aparecem em
negrito; ao fechar a lista, todas passam a contar como lidas.
"""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.services.notificacao_service import Notificacao
from app.utils.icons import icone


class NotificacoesDialog(QDialog):
    """Mostra as notificações recebidas, da mais nova para a mais antiga."""

    def __init__(self, notificacoes: list[Notificacao], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Notificações")
        self.resize(620, 520)

        nao_lidas = sum(1 for n in notificacoes if not n.lida)
        if not notificacoes:
            texto = "Nenhuma ação manual de funcionário até agora."
        elif nao_lidas:
            texto = f"{nao_lidas} nova(s). O que os funcionários fizeram à mão:"
        else:
            texto = "Nada novo. O que os funcionários fizeram à mão:"
        cabecalho = QLabel(texto)
        cabecalho.setWordWrap(True)

        self._lista = QListWidget()
        self._lista.setWordWrap(True)
        for notificacao in notificacoes:
            item = QListWidgetItem(
                f"{notificacao.data_hora.astimezone():%d/%m/%Y %H:%M}  ·  {notificacao.funcionario}\n"
                f"{notificacao.descricao}"
            )
            if not notificacao.lida:
                fonte = QFont(item.font())
                fonte.setBold(True)
                item.setFont(fonte)
            self._lista.addItem(item)

        botao_fechar = QPushButton("Fechar")
        botao_fechar.setIcon(icone("X"))
        botao_fechar.setMinimumHeight(38)
        botao_fechar.clicked.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addWidget(cabecalho)
        layout.addWidget(self._lista, 1)
        layout.addWidget(botao_fechar)
