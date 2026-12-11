"""Tela de Configurações (PySide6).

Visível apenas para Administrador. Reúne duas sub-abas: "Geral" (modo de
data padrão usado em Adicionar Compra e Receber Conta, pasta de XMLs de
NF-e usada na importação de vendas a prazo, tema e importação/verificação
de duplicados) e "Usuários" (gestão de contas do sistema — antes uma aba
própria, ver ``app.views.usuario_view``). A pasta de backup já é editável
na própria aba "Backup" (etapa 7).

Conexão com o banco é exibida apenas de forma informativa — alterá-la
exige reiniciar o sistema (é lida do arquivo ``.env`` na inicialização),
então não é editável por aqui. O tema (claro/escuro) já é editável, mas
também só tem efeito depois de reiniciar o sistema (é aplicado uma única
vez, na inicialização, em ``app/main.py``).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.config.logging_config import logger
from app.config.settings import settings
from app.controllers.configuracao_controller import ConfiguracaoController
from app.controllers.xml_importacao_controller import XmlImportacaoController
from app.services.auth_service import UsuarioAutenticado
from app.services.configuracao_service import ModoDataPadrao, ModoTema
from app.services.juros_service import DIAS_ENTRE_ACRESCIMOS, ConfiguracaoJuros, juros
from app.utils.formatacao import formatar_reais
from app.utils.exceptions import ErroDeNegocio
from app.utils.icons import icone
from app.views.mesclar_clientes_view import MesclarClientesDialog
from app.views.usuario_view import UsuarioView
from app.views.xml_importacao_view import ImportarXmlDialog

_ROTULOS_MODO_DATA = {
    ModoDataPadrao.DIA_ATUAL: "Dia atual",
    ModoDataPadrao.DIA_ANTERIOR: "Dia anterior",
}

_ROTULOS_TEMA = {
    ModoTema.CLARO: "Claro",
    ModoTema.ESCURO: "Escuro",
}


class ConfiguracoesView(QWidget):
    """Tela de configurações globais do sistema."""

    def __init__(self, usuario_logado: UsuarioAutenticado) -> None:
        super().__init__()
        self._controller = ConfiguracaoController(usuario_logado)
        self._xml_controller = XmlImportacaoController(usuario_logado)
        self._usuario_logado = usuario_logado

        titulo = QLabel("Configurações")
        titulo.setProperty("papel", "titulo")

        abas = QTabWidget()
        abas.addTab(self._construir_aba_geral(), "Geral")
        abas.addTab(UsuarioView(usuario_logado), "Usuários")
        abas.addTab(self._construir_aba_juros(), "Juros por atraso")

        layout = QVBoxLayout()
        layout.addWidget(titulo)
        layout.addWidget(abas)
        self.setLayout(layout)

    # -- Sub-aba: Geral -------------------------------------------------------

    def _construir_aba_geral(self) -> QWidget:
        pagina = QWidget()

        info_conexao = QLabel(
            f"Servidor: {settings.database.host}:{settings.database.port}  •  "
            f"Banco: {settings.database.name}\n"
            "(Editável apenas no arquivo .env deste computador — requer reiniciar o sistema.)"
        )
        info_conexao.setWordWrap(True)
        info_conexao.setProperty("papel", "secundario")

        self._campo_modo_data = QComboBox()
        for modo, rotulo in _ROTULOS_MODO_DATA.items():
            self._campo_modo_data.addItem(rotulo, userData=modo)
        self._campo_modo_data.setMinimumHeight(36)

        botao_salvar_modo_data = QPushButton("Salvar Modo de Data")
        botao_salvar_modo_data.setIcon(icone("DEVICE_FLOPPY"))
        botao_salvar_modo_data.setMinimumHeight(40)
        botao_salvar_modo_data.clicked.connect(self._salvar_modo_data)

        self._campo_tema = QComboBox()
        for tema, rotulo in _ROTULOS_TEMA.items():
            self._campo_tema.addItem(rotulo, userData=tema)
        self._campo_tema.setMinimumHeight(36)

        botao_salvar_tema = QPushButton("Salvar Tema")
        botao_salvar_tema.setIcon(icone("DEVICE_FLOPPY"))
        botao_salvar_tema.setMinimumHeight(40)
        botao_salvar_tema.clicked.connect(self._salvar_tema)

        self._campo_pasta_xml = QLineEdit()
        self._campo_pasta_xml.setReadOnly(True)
        self._campo_pasta_xml.setMinimumHeight(36)

        botao_escolher_pasta_xml = QPushButton("Escolher Pasta de XMLs")
        botao_escolher_pasta_xml.setIcon(icone("FOLDER"))
        botao_escolher_pasta_xml.setMinimumHeight(40)
        botao_escolher_pasta_xml.clicked.connect(self._escolher_pasta_xml)

        botao_importar_xml_agora = QPushButton("Importar XMLs Agora")
        botao_importar_xml_agora.setIcon(icone("UPLOAD", cor="#ffffff"))
        botao_importar_xml_agora.setMinimumHeight(42)
        botao_importar_xml_agora.setProperty("importancia", "primaria")
        botao_importar_xml_agora.clicked.connect(self._importar_xml_agora)

        self._label_ultima_importacao = QLabel()
        self._label_ultima_importacao.setProperty("papel", "secundario")

        botao_mesclar_duplicados = QPushButton("Verificar Clientes Duplicados")
        botao_mesclar_duplicados.setIcon(icone("GIT_MERGE"))
        botao_mesclar_duplicados.setMinimumHeight(42)
        botao_mesclar_duplicados.clicked.connect(self._verificar_duplicados)

        layout = QVBoxLayout(pagina)
        layout.addWidget(QLabel("Conexão com o banco de dados:"))
        layout.addWidget(info_conexao)
        layout.addSpacing(12)
        layout.addWidget(
            QLabel(
                "Modo de data padrão sugerida em Adicionar Compra e Receber Conta\n"
                "(a data sempre pode ser alterada manualmente em cada lançamento):"
            )
        )
        layout.addWidget(self._campo_modo_data)
        layout.addWidget(botao_salvar_modo_data)
        layout.addSpacing(12)
        layout.addWidget(QLabel("Tema (requer reiniciar o sistema para ter efeito):"))
        layout.addWidget(self._campo_tema)
        layout.addWidget(botao_salvar_tema)
        layout.addSpacing(12)
        layout.addWidget(QLabel("Pasta de XMLs de NF-e (importação de vendas a prazo):"))
        layout.addWidget(self._campo_pasta_xml)
        layout.addWidget(botao_escolher_pasta_xml)
        layout.addWidget(botao_importar_xml_agora)
        layout.addWidget(self._label_ultima_importacao)
        layout.addWidget(botao_mesclar_duplicados)
        layout.addStretch()

        self._carregar_modo_data_atual()
        self._carregar_tema_atual()
        self._carregar_pasta_xml_atual()
        self._carregar_ultima_importacao()
        return pagina

    # -- Sub-aba: Juros por atraso --------------------------------------------

    def _construir_aba_juros(self) -> QWidget:
        pagina = QWidget()

        self._explicacao_juros = QLabel()
        self._explicacao_juros.setWordWrap(True)

        self._caixa_juros_ativo = QCheckBox("Cobrar juros por atraso")
        self._caixa_juros_ativo.setProperty("papel", "caixa_visivel")

        self._campo_dias_juros = QSpinBox()
        self._campo_dias_juros.setRange(1, 365)
        self._campo_dias_juros.setSuffix(" dias")
        self._campo_multa_juros = QDoubleSpinBox()
        self._campo_acrescimo_juros = QDoubleSpinBox()
        for campo in (self._campo_multa_juros, self._campo_acrescimo_juros):
            campo.setRange(0, 100)
            campo.setDecimals(2)
            campo.setSingleStep(0.5)
            campo.setSuffix(" %")
        for campo in (self._campo_dias_juros, self._campo_multa_juros, self._campo_acrescimo_juros):
            campo.setMinimumHeight(36)
            campo.setMaximumWidth(140)
            campo.valueChanged.connect(self._atualizar_explicacao_juros)

        grade = QGridLayout()
        grade.addWidget(QLabel("Começar a cobrar com quantos dias de atraso:"), 0, 0)
        grade.addWidget(self._campo_dias_juros, 0, 1)
        grade.addWidget(QLabel("Multa ao completar o prazo:"), 1, 0)
        grade.addWidget(self._campo_multa_juros, 1, 1)
        grade.addWidget(QLabel(f"Acréscimo a cada {DIAS_ENTRE_ACRESCIMOS} dias depois do prazo:"), 2, 0)
        grade.addWidget(self._campo_acrescimo_juros, 2, 1)
        grade.setColumnStretch(2, 1)

        self._label_situacao_juros = QLabel()
        self._label_situacao_juros.setProperty("papel", "secundario")

        botao_salvar = QPushButton("Salvar Juros")
        botao_salvar.setIcon(icone("DEVICE_FLOPPY"))
        botao_salvar.setMinimumHeight(40)
        botao_salvar.clicked.connect(self._salvar_juros)

        layout = QVBoxLayout(pagina)
        layout.addWidget(self._caixa_juros_ativo)
        layout.addLayout(grade)
        layout.addSpacing(8)
        layout.addWidget(self._explicacao_juros)
        layout.addWidget(self._label_situacao_juros)
        layout.addWidget(botao_salvar)
        layout.addStretch()

        self._carregar_juros()
        return pagina

    def _atualizar_explicacao_juros(self, *_args) -> None:
        """Explica a regra com os valores digitados, com um exemplo de R$ 100,00."""
        dias = self._campo_dias_juros.value()
        multa = Decimal(str(self._campo_multa_juros.value()))
        acrescimo = Decimal(str(self._campo_acrescimo_juros.value()))
        configuracao = ConfiguracaoJuros(
            ativo=True, dias_para_comecar=dias, ligado_em=None,
            multa_percentual=multa, acrescimo_percentual=acrescimo,
        )
        hoje = date.today()
        exemplos = ", ".join(
            f"{formatar_reais(Decimal('100') + juros(Decimal('100'), hoje - timedelta(days=d), hoje, configuracao))}"
            f" no {d}º dia"
            for d in (dias, dias + DIAS_ENTRE_ACRESCIMOS, dias + 2 * DIAS_ENTRE_ACRESCIMOS)
        )
        porcento = lambda valor: f"{valor:.2f}".rstrip("0").rstrip(".").replace(".", ",") + "%"  # noqa: E731
        self._explicacao_juros.setText(
            "<b>Como funciona</b> (para cada compra em aberto, contando da data da compra):<br>"
            f"• até {dias - 1} dias de atraso: sem juros;<br>"
            f"• ao completar {dias} dias: multa de <b>{porcento(multa)}</b> sobre a compra;<br>"
            f"• a cada <b>{DIAS_ENTRE_ACRESCIMOS} dias</b> depois disso: mais <b>{porcento(acrescimo)}</b>, "
            "sobre o valor já com juros.<br><br>"
            f"Exemplo com R$ 100,00: {exemplos}.<br><br>"
            "Os juros aparecem escritos como <b>juros por atraso</b> na ficha, no extrato, no "
            "recebimento e no lembrete do WhatsApp. Ao receber, o Administrador pode dispensá-los.<br>"
            "Ao ligar, os juros já valem desde a data de cada compra: contas antigas já entram com juros."
        )

    def _carregar_juros(self) -> None:
        try:
            configuracao = self._controller.obter_juros()
        except Exception:
            logger.exception("Falha ao carregar a configuração dos juros.")
            return
        self._juros_estavam_ativos = configuracao.ativo
        self._caixa_juros_ativo.setChecked(configuracao.ativo)
        self._campo_dias_juros.setValue(configuracao.dias_para_comecar)
        self._campo_multa_juros.setValue(float(configuracao.multa_percentual))
        self._campo_acrescimo_juros.setValue(float(configuracao.acrescimo_percentual))
        if configuracao.ativo and configuracao.ligado_em is not None:
            self._label_situacao_juros.setText(f"Ligados desde {configuracao.ligado_em:%d/%m/%Y}.")
        elif configuracao.ativo:
            self._label_situacao_juros.setText("Ligados.")
        else:
            self._label_situacao_juros.setText("Desligados: nenhuma conta tem juros.")
        self._atualizar_explicacao_juros()

    def _salvar_juros(self) -> None:
        ativo = self._caixa_juros_ativo.isChecked()
        dias = self._campo_dias_juros.value()
        multa = Decimal(str(self._campo_multa_juros.value()))
        acrescimo = Decimal(str(self._campo_acrescimo_juros.value()))
        if ativo and not getattr(self, "_juros_estavam_ativos", False):
            resposta = QMessageBox.question(
                self,
                "Ligar os juros por atraso?",
                f"As compras com {dias} dias de atraso ou mais passam a ter juros já, contando "
                "desde a data de cada compra.\n\nContas antigas em aberto entram com juros hoje. Ligar?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if resposta != QMessageBox.StandardButton.Yes:
                return
        try:
            self._controller.definir_juros(ativo, dias, multa, acrescimo)
        except (ErroDeNegocio, ValueError) as exc:
            QMessageBox.warning(self, "Não foi possível salvar", str(exc))
            return
        except Exception:
            logger.exception("Falha inesperada ao salvar a configuração dos juros.")
            QMessageBox.critical(self, "Erro inesperado", "Não foi possível salvar a configuração.")
            return
        self._carregar_juros()
        QMessageBox.information(self, "Configuração salva", "Juros por atraso atualizados.")

    def _carregar_tema_atual(self) -> None:
        try:
            tema_atual = self._controller.obter_tema()
        except Exception:
            logger.exception("Falha ao carregar o tema configurado.")
            return
        indice = self._campo_tema.findData(tema_atual)
        if indice >= 0:
            self._campo_tema.setCurrentIndex(indice)

    def _salvar_tema(self) -> None:
        tema_selecionado: ModoTema = self._campo_tema.currentData()
        try:
            self._controller.definir_tema(tema_selecionado)
        except (ErroDeNegocio, ValueError) as exc:
            QMessageBox.warning(self, "Não foi possível salvar", str(exc))
            return
        except Exception:
            logger.exception("Falha inesperada ao salvar o tema.")
            QMessageBox.critical(self, "Erro inesperado", "Não foi possível salvar a configuração.")
            return

        QMessageBox.information(
            self, "Configuração salva", "Tema atualizado. Reinicie o sistema para aplicar."
        )

    def _carregar_modo_data_atual(self) -> None:
        try:
            modo_atual = self._controller.obter_modo_data_padrao()
        except Exception:
            logger.exception("Falha ao carregar o modo de data padrão configurado.")
            return
        indice = self._campo_modo_data.findData(modo_atual)
        if indice >= 0:
            self._campo_modo_data.setCurrentIndex(indice)

    def _salvar_modo_data(self) -> None:
        modo_selecionado: ModoDataPadrao = self._campo_modo_data.currentData()
        try:
            self._controller.definir_modo_data_padrao(modo_selecionado)
        except (ErroDeNegocio, ValueError) as exc:
            QMessageBox.warning(self, "Não foi possível salvar", str(exc))
            return
        except Exception:
            logger.exception("Falha inesperada ao salvar o modo de data padrão.")
            QMessageBox.critical(self, "Erro inesperado", "Não foi possível salvar a configuração.")
            return

        QMessageBox.information(self, "Configuração salva", "Modo de data padrão atualizado.")

    def _carregar_pasta_xml_atual(self) -> None:
        try:
            self._campo_pasta_xml.setText(self._xml_controller.obter_pasta_xml())
        except Exception:
            logger.exception("Falha ao carregar a pasta de XMLs configurada.")
            self._campo_pasta_xml.setText("")

    def _escolher_pasta_xml(self) -> None:
        pasta = QFileDialog.getExistingDirectory(
            self, "Escolher Pasta de XMLs", self._campo_pasta_xml.text()
        )
        if not pasta:
            return

        try:
            self._xml_controller.definir_pasta_xml(pasta)
        except (ErroDeNegocio, ValueError) as exc:
            QMessageBox.warning(self, "Não foi possível salvar a pasta", str(exc))
            return
        except Exception:
            logger.exception("Falha inesperada ao salvar a pasta de XMLs.")
            QMessageBox.critical(self, "Erro inesperado", "Não foi possível salvar a pasta de XMLs.")
            return

        self._campo_pasta_xml.setText(pasta)

    def _carregar_ultima_importacao(self) -> None:
        try:
            data_hora = self._xml_controller.data_ultima_importacao()
        except Exception:
            logger.exception("Falha ao carregar a data da última importação de XML.")
            self._label_ultima_importacao.setText("")
            return
        if data_hora is None:
            self._label_ultima_importacao.setText("Nenhuma importação feita ainda.")
        else:
            self._label_ultima_importacao.setText(
                f"Última importação: {data_hora:%d/%m/%Y} às {data_hora:%H:%M}"
            )

    def _importar_xml_agora(self) -> None:
        dialogo = ImportarXmlDialog(self._usuario_logado, self)
        dialogo.exec()
        self._carregar_ultima_importacao()

    def _verificar_duplicados(self) -> None:
        dialogo = MesclarClientesDialog(self._usuario_logado, self)
        dialogo.exec()
