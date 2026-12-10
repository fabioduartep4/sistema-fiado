"""Controller de configurações.

Faz a ponte entre a tela Configurações (``app.views.configuracoes_view``) e
o ``app.services.configuracao_service``.
"""

from __future__ import annotations

from decimal import Decimal

from app.services import configuracao_service, juros_service
from app.services.auth_service import UsuarioAutenticado
from app.services.configuracao_service import ModoDataPadrao, ModoTema
from app.services.juros_service import ConfiguracaoJuros


class ConfiguracaoController:
    """Controlador da tela de Configurações.

    Attributes:
        usuario_logado: Usuário autenticado que está operando a tela
            (as alterações exigem perfil Administrador).
    """

    def __init__(self, usuario_logado: UsuarioAutenticado) -> None:
        self.usuario_logado = usuario_logado

    def obter_modo_data_padrao(self) -> ModoDataPadrao:
        """Obtém o modo de data padrão configurado."""
        return configuracao_service.obter_modo_data_padrao()

    def definir_modo_data_padrao(self, modo: ModoDataPadrao) -> None:
        """Define o modo de data padrão (configuração global)."""
        configuracao_service.definir_modo_data_padrao(self.usuario_logado, modo)

    def obter_tema(self) -> ModoTema:
        """Obtém o tema configurado (claro ou escuro)."""
        return configuracao_service.obter_tema()

    def definir_tema(self, tema: ModoTema) -> None:
        """Define o tema do sistema (configuração global; requer reiniciar)."""
        configuracao_service.definir_tema(self.usuario_logado, tema)

    def obter_juros(self) -> ConfiguracaoJuros:
        """Como os juros por atraso estão configurados."""
        return juros_service.obter_configuracao()

    def definir_juros(
        self, ativo: bool, dias_para_comecar: int, multa_percentual: Decimal, acrescimo_percentual: Decimal
    ) -> None:
        """Liga/desliga os juros por atraso e define prazo e porcentagens (só Administrador)."""
        juros_service.definir_configuracao(
            self.usuario_logado, ativo, dias_para_comecar, multa_percentual, acrescimo_percentual
        )

