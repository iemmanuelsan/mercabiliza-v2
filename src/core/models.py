"""Modelos de domínio.

O código original transitava um ``dict`` de ~30 chaves entre APIs, exporters e
UI. Qualquer erro de digitação em uma chave só aparecia em runtime, dentro de
um `KeyError` no meio da geração do PDF. Dataclasses dão autocomplete,
checagem estática e defaults seguros.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any


@dataclass(frozen=True, slots=True)
class DiagnosticoCNAE:
    anexo: str
    aliquota_inicial: str
    tem_fator_r: bool
    is_minimercado: bool
    resumo: str
    dica_engenharia: str


@dataclass(frozen=True, slots=True)
class AtividadeCNAE:
    codigo: str
    descricao: str
    diagnostico: DiagnosticoCNAE

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"{self.codigo} - {self.descricao}"


@dataclass(frozen=True, slots=True)
class Socio:
    nome: str
    qualificacao: str
    faixa_etaria: str = "N/A"


@dataclass(frozen=True, slots=True)
class Endereco:
    logradouro: str = ""
    numero: str = ""
    bairro: str = ""
    municipio: str = ""
    uf: str = ""
    cep: str = ""
    cod_ibge: str = "N/A"
    regiao: str = "Brasil"
    # Acrescentado no fim de propósito: manter a ordem posicional dos campos
    # existentes intacta para não quebrar chamadas já escritas.
    complemento: str = ""

    @property
    def complemento_limpo(self) -> str:
        """Complemento da Receita normalizado para uso em documento.

        O campo vem sujo da base da Receita Federal, e é lixo de digitação de
        quem preencheu o cadastro — não erro nosso. Um caso real:

            "CASA CASA CASA CASA ;CASA TERREO ;CASA TERREO"

        que saía assim mesmo no contrato, com o ``;`` colado na palavra
        seguinte e a repetição toda. Três limpezas, nesta ordem:

        1. **Separadores.** O ``;`` vira vírgula com espaço. É de onde vinha o
           "palavra ;palavra".
        2. **Palavra repetida em sequência.** "CASA CASA CASA CASA" vira
           "CASA". Só colapsa repetição CONSECUTIVA: "SALA 2 SALA 3" continua
           inteiro, porque as palavras iguais não estão coladas.
        3. **Trecho contido em outro.** Se as palavras de um trecho são um
           subconjunto das de outro, o menor sai: {CASA} ⊂ {CASA, TERREO},
           então "CASA, CASA TERREO" vira "CASA TERREO".

        A comparação do item 3 é por CONJUNTO DE PALAVRAS, não por prefixo de
        texto. Por prefixo, "SALA 1" seria engolido por "SALA 10" — que são
        endereços diferentes.
        """
        bruto = (self.complemento or "").strip()
        if not bruto:
            return ""

        trechos: list[str] = []
        for pedaco in re.split(r"[;,]", bruto):
            palavras = pedaco.split()
            if not palavras:
                continue

            # (2) colapsa repetição consecutiva
            enxuto: list[str] = []
            for palavra in palavras:
                if not enxuto or enxuto[-1].casefold() != palavra.casefold():
                    enxuto.append(palavra)
            trechos.append(" ".join(enxuto))

        # (3) remove trecho cujas palavras já estão contidas em outro
        finais: list[str] = []
        for trecho in trechos:
            atual = {p.casefold() for p in trecho.split()}
            if any(
                atual < {p.casefold() for p in outro.split()}
                for outro in trechos
                if outro != trecho
            ):
                continue
            if trecho not in finais:  # remove duplicata exata
                finais.append(trecho)

        return ", ".join(finais)

    @property
    def logradouro_numero(self) -> str:
        base = f"{self.logradouro}, {self.numero}".strip(", ")
        complemento = self.complemento_limpo
        return f"{base}, {complemento}" if complemento else base

    @property
    def linha_completa(self) -> str:
        partes = [
            p
            for p in (
                self.logradouro_numero,
                self.bairro,
                f"{self.municipio}/{self.uf}".strip("/"),
            )
            if p
        ]
        base = " - ".join(partes)
        return f"{base} - CEP: {self.cep}" if self.cep else base

    @property
    def cep_formatado(self) -> str:
        digitos = "".join(c for c in self.cep if c.isdigit())
        return f"{digitos[:5]}-{digitos[5:]}" if len(digitos) == 8 else self.cep

    @property
    def linha_juridica(self) -> str:
        """Endereço no padrão de qualificação contratual."""
        partes = [p for p in (self.logradouro_numero, self.bairro) if p]
        base = ", ".join(partes)
        cidade = f"{self.municipio}/{self.uf}".strip("/")
        if cidade:
            base = f"{base}, {cidade}" if base else cidade
        return f"{base}, CEP {self.cep_formatado}" if self.cep else base

    @property
    def linha_juridica_negrito(self) -> str:
        """Endereço com logradouro, bairro, cidade e CEP em negrito.

        Marcadores ``**`` — o gerador de PDF converte para ``<b>``.

        A CIDADE passou a sair em negrito na revisão de 01/09/2026. Antes ela
        ficava em texto normal no meio de um endereço todo destacado, o que
        deixava justamente o dado de foro e competência menos visível que o
        número da rua. Quem confere um contrato procura a cidade.
        """
        partes = []
        cabeca = ", ".join(p for p in (self.logradouro_numero, self.bairro) if p)
        if cabeca:
            partes.append(f"**{cabeca}**")
        cidade = f"{self.municipio}/{self.uf}".strip("/")
        if cidade:
            partes.append(f"**{cidade}**")
        base = ", ".join(partes)
        if self.cep:
            return (
                f"{base}, **CEP {self.cep_formatado}**"
                if base
                else f"**CEP {self.cep_formatado}**"
            )
        return base

    @property
    def esta_preenchido(self) -> bool:
        return bool(self.logradouro and self.municipio and self.uf)


@dataclass(frozen=True, slots=True)
class SituacaoCadastral:
    """Somente o que é efetivamente verificável em base pública.

    ATENÇÃO: a versão anterior devolvia "🟢 Regularidade FGTS" e
    "🟢 CNDT sem pendências" como texto fixo, sem consultar nada. Isso é uma
    afirmação de regularidade não verificada em um documento entregue ao
    cliente. Aqui os campos não consultados são explicitamente marcados como
    NÃO VERIFICADOS.
    """

    situacao_receita: str = "DESCONHECIDA"
    data_situacao: str = ""

    @property
    def esta_ativa(self) -> bool:
        return self.situacao_receita.strip().upper() == "ATIVA"

    @property
    def rotulo_receita(self) -> str:
        icone = "🟢" if self.esta_ativa else "🔴"
        return f"{icone} {self.situacao_receita} na Receita Federal"

    @property
    def pendentes_de_verificacao(self) -> tuple[str, ...]:
        return (
            "CND Federal (RFB/PGFN) — exige emissão no e-CAC",
            "CRF/FGTS — exige consulta na Caixa",
            "CNDT — exige consulta no TST",
            "Certidões estaduais e municipais",
        )


@dataclass(slots=True)
class Empresa:
    cnpj: str
    razao_social: str = ""
    nome_fantasia: str = ""
    matriz_filial: str = "MATRIZ"
    data_abertura: str = ""
    natureza_juridica: str = ""
    porte: str = ""
    capital_social: float = 0.0
    emails: tuple[str, ...] = ()
    telefones: tuple[str, ...] = ()
    # ⚠️ Tri-estado: ``None`` significa "nenhum provedor informou".
    #
    # Como ``bool`` puro, a ausência de informação virava ``False`` e um MEI
    # saía classificado como Simples Nacional / Anexo I / 4% da receita — o
    # correto para MEI é DAS fixo de pouco mais de R$ 80 por mês. Ver
    # ``_booleano_ou_nulo`` em services/cnpj_providers.py.
    optante_simples: bool | None = None
    optante_mei: bool | None = None
    # Datas de opção e de exclusão, como os provedores devolvem (ISO ou
    # dd/mm/aaaa — quem formata é o exportador). Vazio = o provedor não
    # informou, e nesse caso a linha simplesmente não é impressa: inventar
    # data em documento que o cliente lê é pior do que omitir.
    #
    # ⚠️ Não dá para derivar o booleano da data nem o contrário. Empresa
    # excluída do Simples continua com `data_opcao` preenchida, e empresa
    # optante tem `data_exclusao` vazia. São quatro informações
    # independentes.
    simples_desde: str = ""
    simples_ate: str = ""
    mei_desde: str = ""
    mei_ate: str = ""
    endereco: Endereco = field(default_factory=Endereco)
    situacao: SituacaoCadastral = field(default_factory=SituacaoCadastral)
    atividade_principal: AtividadeCNAE | None = None
    atividades_secundarias: tuple[AtividadeCNAE, ...] = ()
    inscricoes_estaduais: tuple[str, ...] = ()
    inscricao_municipal: str = "Não identificada em busca pública"
    socios: tuple[Socio, ...] = ()
    fontes: tuple[str, ...] = ()
    consultado_em: date = field(default_factory=date.today)

    # ---------------------------------------------------------------- #
    @property
    def regime(self) -> str:
        """Regime tributário — nunca afirma o que não se sabe.

        Todo MEI é optante do Simples. Então "Simples = sim, MEI = ?" é
        exatamente o formato que um MEI assume quando a base do provedor está
        desatualizada, e devolver "Simples Nacional" nesse caso é escolher no
        chute a resposta que erra por ordem de grandeza.
        """
        if self.optante_mei is True:
            return "MEI"
        if self.optante_simples is True:
            return (
                "Simples Nacional"
                if self.optante_mei is False
                else "Simples Nacional (confirmar se é MEI)"
            )
        if self.optante_simples is False:
            return "Lucro Presumido / Real"
        return "Regime não informado pelos provedores"

    @property
    def mei_confirmado(self) -> bool:
        return self.optante_mei is True

    @property
    def regime_incerto(self) -> bool:
        """Verdadeiro quando não dá para afirmar se a empresa é MEI.

        Quem consome isto deve evitar apresentar anexo e alíquota do Simples
        como se fossem os números desta empresa.
        """
        return self.optante_mei is not False and not self.mei_confirmado

    @property
    def email_str(self) -> str:
        return ", ".join(self.emails) if self.emails else "Não informado"

    @property
    def telefone_str(self) -> str:
        return ", ".join(self.telefones) if self.telefones else "Não informado"

    @property
    def telefone_principal(self) -> str:
        """Primeiro telefone da lista.

        Bug corrigido: o código anterior concatenava TODOS os telefones,
        removia os não-dígitos e cortava os 11 primeiros — produzindo um
        número inexistente sempre que a empresa tinha mais de uma linha.
        """
        return self.telefones[0] if self.telefones else ""

    @property
    def tem_risco_societario(self) -> bool:
        return len(self.socios) > 1

    @property
    def cnae_principal_str(self) -> str:
        return str(self.atividade_principal) if self.atividade_principal else "Não informado"

    def to_row(self) -> dict[str, Any]:
        """Linha achatada para DataFrame / persistência."""
        return {
            "cnpj": self.cnpj,
            "razao_social": self.razao_social,
            "nome_fantasia": self.nome_fantasia,
            "situacao": self.situacao.situacao_receita,
            "regime": self.regime,
            "porte": self.porte,
            "email": self.email_str,
            "telefone": self.telefone_str,
            "municipio": self.endereco.municipio,
            "uf": self.endereco.uf,
            "cnae_principal": self.cnae_principal_str,
            "anexo": self.atividade_principal.diagnostico.anexo
            if self.atividade_principal
            else "",
            "capital_social": self.capital_social,
            "consultado_em": self.consultado_em.isoformat(),
        }


def texto_inscricao_estadual(numero: str, uf: str, ativa: bool) -> str:
    """Texto único de uma IE: ``"123 - SP"``, ou ``"123 - SP (INATIVA)"``.

    Sem UF, mostra só o número: ``"123"`` ou ``"123 (INATIVA)"``.

    Fonte única do formato, usada pela API (``api.py``) e pelo Streamlit
    (``cnpj_providers``). Mudar aqui muda os dois.
    """
    numero, uf = numero.strip(), uf.strip().upper()
    texto = f"{numero} - {uf}" if uf else numero  # UF vazia: só o número
    return texto if ativa else f"{texto} (INATIVA)"


def formatar_inscricoes_estaduais(
    itens: Iterable[tuple[str, str, bool | None]],
) -> tuple[str, ...]:
    """Converte ``(numero, uf, ativa)`` em textos, ativas primeiro.

    - Descarta número vazio.
    - ``ativa=None`` (a fonte não informou) conta como INATIVA: na dúvida,
      o cartão não apresenta a IE como válida.
    - A ordem original se mantém dentro de cada grupo (``sorted`` é estável).
    """
    validos = [(n, u, a is True) for n, u, a in itens if n and n.strip()]
    validos.sort(key=lambda it: not it[2])
    return tuple(texto_inscricao_estadual(n, u, a) for n, u, a in validos)
