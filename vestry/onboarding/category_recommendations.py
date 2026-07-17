"""Deterministic category recommendations for onboarding drafts."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True, slots=True)
class _CatalogNode:
    semantic_id: str
    name: str
    category_type: Literal["income", "expense"]
    parent_semantic_id: str | None = None


_SHARED_SKELETON = (
    _CatalogNode("expense.housing", "Housing & utilities", "expense"),
    _CatalogNode(
        "expense.housing.rent",
        "Rent",
        "expense",
        "expense.housing",
    ),
    _CatalogNode(
        "expense.housing.utilities",
        "Utilities",
        "expense",
        "expense.housing",
    ),
    _CatalogNode("expense.food", "Food", "expense"),
    _CatalogNode(
        "expense.food.groceries",
        "Groceries",
        "expense",
        "expense.food",
    ),
    _CatalogNode(
        "expense.food.dining_out",
        "Dining out",
        "expense",
        "expense.food",
    ),
    _CatalogNode("expense.transport", "Transport", "expense"),
    _CatalogNode("expense.health_wellbeing", "Health & wellbeing", "expense"),
    _CatalogNode("expense.lifestyle", "Lifestyle", "expense"),
    _CatalogNode("expense.other", "Other", "expense"),
    _CatalogNode("income.sources", "Income sources", "income"),
    _CatalogNode(
        "income.salary_wages",
        "Salary & wages",
        "income",
        "income.sources",
    ),
    _CatalogNode(
        "income.other",
        "Other income",
        "income",
        "income.sources",
    ),
)

_HOUSING_CONTRIBUTION = _CatalogNode(
    "expense.housing.contribution",
    "Household contribution",
    "expense",
    "expense.housing",
)
_MORTGAGE_PROPERTY_CHARGES = _CatalogNode(
    "expense.housing.mortgage_property_charges",
    "Mortgage & property charges",
    "expense",
    "expense.housing",
)
_PROPERTY_CHARGES = _CatalogNode(
    "expense.housing.property_charges",
    "Property charges",
    "expense",
    "expense.housing",
)
_HOME_MAINTENANCE = _CatalogNode(
    "expense.housing.home_maintenance",
    "Home maintenance",
    "expense",
    "expense.housing",
)
_EDUCATION_DEVELOPMENT = _CatalogNode(
    "expense.education_development",
    "Education & development",
    "expense",
)
_SUPPORT_PART_TIME_INCOME = _CatalogNode(
    "income.support_part_time",
    "Support & part-time income",
    "income",
    "income.sources",
)
_WORK_TAXES = (
    _CatalogNode("expense.work_taxes", "Work & taxes", "expense"),
    _CatalogNode(
        "expense.work_taxes.business_costs",
        "Business costs",
        "expense",
        "expense.work_taxes",
    ),
    _CatalogNode(
        "expense.work_taxes.taxes_professional_fees",
        "Taxes & professional fees",
        "expense",
        "expense.work_taxes",
    ),
)
_BUSINESS_REVENUE = _CatalogNode(
    "income.business_revenue",
    "Business revenue",
    "income",
    "income.sources",
)
_CONTRACT_GIG_INCOME = _CatalogNode(
    "income.contract_gig",
    "Contract & gig income",
    "income",
    "income.sources",
)
_SUPPORT_BENEFITS_INCOME = _CatalogNode(
    "income.support_benefits",
    "Support & benefits",
    "income",
    "income.sources",
)
_HOUSEHOLD_CARE = _CatalogNode(
    "expense.household_care",
    "Household & care",
    "expense",
)
_HOUSEHOLD_CARE_BY_RESPONSIBILITY = {
    "dependent_children": _CatalogNode(
        "expense.household_care.childcare",
        "Childcare",
        "expense",
        "expense.household_care",
    ),
    "adult_dependents": _CatalogNode(
        "expense.household_care.adult_care",
        "Adult care",
        "expense",
        "expense.household_care",
    ),
    "recurring_family_support": _CatalogNode(
        "expense.household_care.family_support",
        "Family support",
        "expense",
        "expense.household_care",
    ),
    "pets": _CatalogNode(
        "expense.household_care.pet_care",
        "Pet care",
        "expense",
        "expense.household_care",
    ),
}
_HEALTH_PROTECTION = (
    _CatalogNode("expense.health_protection", "Health & protection", "expense"),
    _CatalogNode(
        "expense.health_protection.medical_care",
        "Medical & care",
        "expense",
        "expense.health_protection",
    ),
    _CatalogNode(
        "expense.health_protection.insurance",
        "Insurance",
        "expense",
        "expense.health_protection",
    ),
)
_PENSION_INCOME = _CatalogNode(
    "income.pension",
    "Pension income",
    "income",
    "income.sources",
)
_PROPERTY_COSTS = _CatalogNode(
    "expense.property_costs",
    "Property costs",
    "expense",
)
_INVESTMENT_INCOME = _CatalogNode(
    "income.investment",
    "Investment income",
    "income",
    "income.sources",
)
_RENTAL_INCOME = _CatalogNode(
    "income.rental",
    "Rental income",
    "income",
    "income.sources",
)
_BANK_FINANCIAL_FEES = _CatalogNode(
    "expense.bank_financial_fees",
    "Bank & financial fees",
    "expense",
)
_ASSET_INCOME = _CatalogNode(
    "income.asset_income",
    "Asset income",
    "income",
    "income.sources",
)

_TRANSLATIONS: dict[str, dict[str, str]] = {
    "zh-Hans": {
        "expense.housing": "住房与公用事业",
        "expense.housing.contribution": "家庭共同支出",
        "expense.housing.rent": "房租",
        "expense.housing.mortgage_property_charges": "房贷与房产费用",
        "expense.housing.property_charges": "房产费用",
        "expense.housing.utilities": "水电与公用事业",
        "expense.housing.home_maintenance": "房屋维护",
        "expense.food": "餐饮",
        "expense.food.groceries": "食品杂货",
        "expense.food.dining_out": "外出就餐",
        "expense.transport": "交通",
        "expense.health_wellbeing": "健康与福祉",
        "expense.health_protection": "健康与保障",
        "expense.health_protection.medical_care": "医疗与照护",
        "expense.health_protection.insurance": "保险",
        "expense.lifestyle": "生活方式",
        "expense.household_care": "家庭与照护",
        "expense.household_care.childcare": "儿童照护",
        "expense.household_care.adult_care": "成人照护",
        "expense.household_care.family_support": "家庭资助",
        "expense.household_care.pet_care": "宠物照护",
        "expense.education_development": "教育与发展",
        "expense.work_taxes": "工作与税务",
        "expense.work_taxes.business_costs": "经营成本",
        "expense.work_taxes.taxes_professional_fees": "税费与专业服务费",
        "expense.property_costs": "房产成本",
        "expense.bank_financial_fees": "银行与金融费用",
        "expense.other": "其他",
        "income.sources": "收入来源",
        "income.salary_wages": "工资与薪金",
        "income.support_part_time": "资助与兼职收入",
        "income.contract_gig": "合同与零工收入",
        "income.business_revenue": "营业收入",
        "income.support_benefits": "资助与福利",
        "income.pension": "养老金收入",
        "income.investment": "投资收入",
        "income.rental": "租金收入",
        "income.asset_income": "资产收入",
        "income.other": "其他收入",
    },
    "zh-Hant": {
        "expense.housing": "住房與公用事業",
        "expense.housing.contribution": "家庭共同支出",
        "expense.housing.rent": "租金",
        "expense.housing.mortgage_property_charges": "房貸與物業費用",
        "expense.housing.property_charges": "物業費用",
        "expense.housing.utilities": "水電與公用事業",
        "expense.housing.home_maintenance": "房屋維護",
        "expense.food": "餐飲",
        "expense.food.groceries": "食品雜貨",
        "expense.food.dining_out": "外出用餐",
        "expense.transport": "交通",
        "expense.health_wellbeing": "健康與福祉",
        "expense.health_protection": "健康與保障",
        "expense.health_protection.medical_care": "醫療與照護",
        "expense.health_protection.insurance": "保險",
        "expense.lifestyle": "生活方式",
        "expense.household_care": "家庭與照護",
        "expense.household_care.childcare": "兒童照護",
        "expense.household_care.adult_care": "成人照護",
        "expense.household_care.family_support": "家庭資助",
        "expense.household_care.pet_care": "寵物照護",
        "expense.education_development": "教育與發展",
        "expense.work_taxes": "工作與稅務",
        "expense.work_taxes.business_costs": "營運成本",
        "expense.work_taxes.taxes_professional_fees": "稅費與專業服務費",
        "expense.property_costs": "物業成本",
        "expense.bank_financial_fees": "銀行與金融費用",
        "expense.other": "其他",
        "income.sources": "收入來源",
        "income.salary_wages": "工資與薪金",
        "income.support_part_time": "資助與兼職收入",
        "income.contract_gig": "合約與零工收入",
        "income.business_revenue": "營業收入",
        "income.support_benefits": "資助與福利",
        "income.pension": "退休金收入",
        "income.investment": "投資收入",
        "income.rental": "租金收入",
        "income.asset_income": "資產收入",
        "income.other": "其他收入",
    },
    "es": {
        "expense.housing": "Vivienda y servicios",
        "expense.housing.contribution": "Aporte al hogar",
        "expense.housing.rent": "Alquiler",
        "expense.housing.mortgage_property_charges": "Hipoteca y gastos de propiedad",
        "expense.housing.property_charges": "Gastos de propiedad",
        "expense.housing.utilities": "Servicios básicos",
        "expense.housing.home_maintenance": "Mantenimiento del hogar",
        "expense.food": "Alimentación",
        "expense.food.groceries": "Supermercado",
        "expense.food.dining_out": "Comidas fuera",
        "expense.transport": "Transporte",
        "expense.health_wellbeing": "Salud y bienestar",
        "expense.health_protection": "Salud y protección",
        "expense.health_protection.medical_care": "Atención médica y cuidados",
        "expense.health_protection.insurance": "Seguros",
        "expense.lifestyle": "Estilo de vida",
        "expense.household_care": "Hogar y cuidados",
        "expense.household_care.childcare": "Cuidado infantil",
        "expense.household_care.adult_care": "Cuidado de adultos",
        "expense.household_care.family_support": "Apoyo familiar",
        "expense.household_care.pet_care": "Cuidado de mascotas",
        "expense.education_development": "Educación y desarrollo",
        "expense.work_taxes": "Trabajo e impuestos",
        "expense.work_taxes.business_costs": "Gastos del negocio",
        "expense.work_taxes.taxes_professional_fees": (
            "Impuestos y honorarios profesionales"
        ),
        "expense.property_costs": "Gastos de la propiedad",
        "expense.bank_financial_fees": "Comisiones bancarias y financieras",
        "expense.other": "Otros",
        "income.sources": "Fuentes de ingresos",
        "income.salary_wages": "Sueldo y salarios",
        "income.support_part_time": "Ingresos de apoyo y trabajo a tiempo parcial",
        "income.contract_gig": "Ingresos por contratos y trabajos ocasionales",
        "income.business_revenue": "Ingresos del negocio",
        "income.support_benefits": "Apoyo y prestaciones",
        "income.pension": "Ingresos de pensión",
        "income.investment": "Ingresos de inversiones",
        "income.rental": "Ingresos por alquiler",
        "income.asset_income": "Ingresos de activos",
        "income.other": "Otros ingresos",
    },
    "fr": {
        "expense.housing": "Logement et services publics",
        "expense.housing.contribution": "Contribution au foyer",
        "expense.housing.rent": "Loyer",
        "expense.housing.mortgage_property_charges": (
            "Prêt immobilier et charges foncières"
        ),
        "expense.housing.property_charges": "Charges foncières",
        "expense.housing.utilities": "Services publics",
        "expense.housing.home_maintenance": "Entretien du logement",
        "expense.food": "Alimentation",
        "expense.food.groceries": "Courses alimentaires",
        "expense.food.dining_out": "Repas à l'extérieur",
        "expense.transport": "Transport",
        "expense.health_wellbeing": "Santé et bien-être",
        "expense.health_protection": "Santé et protection",
        "expense.health_protection.medical_care": "Soins médicaux",
        "expense.health_protection.insurance": "Assurance",
        "expense.lifestyle": "Mode de vie",
        "expense.household_care": "Foyer et soins",
        "expense.household_care.childcare": "Garde d'enfants",
        "expense.household_care.adult_care": "Prise en charge d'adultes",
        "expense.household_care.family_support": "Soutien familial",
        "expense.household_care.pet_care": "Soins aux animaux",
        "expense.education_development": "Éducation et développement",
        "expense.work_taxes": "Travail et impôts",
        "expense.work_taxes.business_costs": "Frais professionnels",
        "expense.work_taxes.taxes_professional_fees": (
            "Impôts et honoraires professionnels"
        ),
        "expense.property_costs": "Frais immobiliers",
        "expense.bank_financial_fees": "Frais bancaires et financiers",
        "expense.other": "Autres",
        "income.sources": "Sources de revenus",
        "income.salary_wages": "Salaires",
        "income.support_part_time": "Aides et revenus à temps partiel",
        "income.contract_gig": "Revenus de contrats et missions",
        "income.business_revenue": "Chiffre d'affaires",
        "income.support_benefits": "Aides et prestations",
        "income.pension": "Revenus de pension",
        "income.investment": "Revenus d'investissement",
        "income.rental": "Revenus locatifs",
        "income.asset_income": "Revenus d'actifs",
        "income.other": "Autres revenus",
    },
    "de": {
        "expense.housing": "Wohnen & Nebenkosten",
        "expense.housing.contribution": "Haushaltsbeitrag",
        "expense.housing.rent": "Miete",
        "expense.housing.mortgage_property_charges": "Hypothek & Immobilienabgaben",
        "expense.housing.property_charges": "Immobilienabgaben",
        "expense.housing.utilities": "Versorgungskosten",
        "expense.housing.home_maintenance": "Instandhaltung",
        "expense.food": "Lebensmittel",
        "expense.food.groceries": "Lebensmitteleinkäufe",
        "expense.food.dining_out": "Auswärts essen",
        "expense.transport": "Mobilität",
        "expense.health_wellbeing": "Gesundheit & Wohlbefinden",
        "expense.health_protection": "Gesundheit & Absicherung",
        "expense.health_protection.medical_care": "Medizin & Pflege",
        "expense.health_protection.insurance": "Versicherungen",
        "expense.lifestyle": "Lebensstil",
        "expense.household_care": "Haushalt & Pflege",
        "expense.household_care.childcare": "Kinderbetreuung",
        "expense.household_care.adult_care": "Pflege Erwachsener",
        "expense.household_care.family_support": "Familienunterstützung",
        "expense.household_care.pet_care": "Haustierpflege",
        "expense.education_development": "Bildung & Entwicklung",
        "expense.work_taxes": "Arbeit & Steuern",
        "expense.work_taxes.business_costs": "Betriebskosten",
        "expense.work_taxes.taxes_professional_fees": "Steuern & Beratungshonorare",
        "expense.property_costs": "Immobilienkosten",
        "expense.bank_financial_fees": "Bank- & Finanzgebühren",
        "expense.other": "Sonstiges",
        "income.sources": "Einkommensquellen",
        "income.salary_wages": "Gehalt & Lohn",
        "income.support_part_time": "Unterstützung & Teilzeiteinkommen",
        "income.contract_gig": "Vertrags- & Gig-Einkommen",
        "income.business_revenue": "Geschäftseinnahmen",
        "income.support_benefits": "Unterstützung & Leistungen",
        "income.pension": "Renteneinkommen",
        "income.investment": "Kapitalerträge",
        "income.rental": "Mieteinnahmen",
        "income.asset_income": "Vermögenseinkommen",
        "income.other": "Sonstige Einnahmen",
    },
    "pt": {
        "expense.housing": "Moradia e serviços essenciais",
        "expense.housing.contribution": "Contribuição doméstica",
        "expense.housing.rent": "Aluguel",
        "expense.housing.mortgage_property_charges": (
            "Financiamento e encargos do imóvel"
        ),
        "expense.housing.property_charges": "Encargos do imóvel",
        "expense.housing.utilities": "Serviços essenciais",
        "expense.housing.home_maintenance": "Manutenção da casa",
        "expense.food": "Alimentação",
        "expense.food.groceries": "Supermercado",
        "expense.food.dining_out": "Refeições fora",
        "expense.transport": "Transporte",
        "expense.health_wellbeing": "Saúde e bem-estar",
        "expense.health_protection": "Saúde e proteção",
        "expense.health_protection.medical_care": "Cuidados médicos",
        "expense.health_protection.insurance": "Seguros",
        "expense.lifestyle": "Estilo de vida",
        "expense.household_care": "Casa e cuidados",
        "expense.household_care.childcare": "Cuidados infantis",
        "expense.household_care.adult_care": "Cuidados de adultos",
        "expense.household_care.family_support": "Apoio familiar",
        "expense.household_care.pet_care": "Cuidados com animais",
        "expense.education_development": "Educação e desenvolvimento",
        "expense.work_taxes": "Trabalho e impostos",
        "expense.work_taxes.business_costs": "Custos do negócio",
        "expense.work_taxes.taxes_professional_fees": (
            "Impostos e honorários profissionais"
        ),
        "expense.property_costs": "Custos do imóvel",
        "expense.bank_financial_fees": "Tarifas bancárias e financeiras",
        "expense.other": "Outros",
        "income.sources": "Fontes de renda",
        "income.salary_wages": "Salário e remuneração",
        "income.support_part_time": "Apoio e renda de meio período",
        "income.contract_gig": "Renda de contratos e trabalhos pontuais",
        "income.business_revenue": "Receita do negócio",
        "income.support_benefits": "Apoio e benefícios",
        "income.pension": "Renda de aposentadoria",
        "income.investment": "Renda de investimentos",
        "income.rental": "Renda de aluguel",
        "income.asset_income": "Renda de ativos",
        "income.other": "Outras rendas",
    },
    "ja": {
        "expense.housing": "住居・公共料金",
        "expense.housing.contribution": "家計負担",
        "expense.housing.rent": "家賃",
        "expense.housing.mortgage_property_charges": "住宅ローン・不動産費用",
        "expense.housing.property_charges": "不動産関連費",
        "expense.housing.utilities": "公共料金",
        "expense.housing.home_maintenance": "住宅メンテナンス",
        "expense.food": "食費",
        "expense.food.groceries": "食料品",
        "expense.food.dining_out": "外食",
        "expense.transport": "交通",
        "expense.health_wellbeing": "健康・ウェルビーイング",
        "expense.health_protection": "健康・保障",
        "expense.health_protection.medical_care": "医療・介護",
        "expense.health_protection.insurance": "保険",
        "expense.lifestyle": "ライフスタイル",
        "expense.household_care": "家計・ケア",
        "expense.household_care.childcare": "育児",
        "expense.household_care.adult_care": "成人介護",
        "expense.household_care.family_support": "家族支援",
        "expense.household_care.pet_care": "ペットケア",
        "expense.education_development": "教育・能力開発",
        "expense.work_taxes": "仕事・税金",
        "expense.work_taxes.business_costs": "事業経費",
        "expense.work_taxes.taxes_professional_fees": "税金・専門家報酬",
        "expense.property_costs": "不動産経費",
        "expense.bank_financial_fees": "銀行・金融手数料",
        "expense.other": "その他",
        "income.sources": "収入源",
        "income.salary_wages": "給与・賃金",
        "income.support_part_time": "支援・パート収入",
        "income.contract_gig": "契約・ギグ収入",
        "income.business_revenue": "事業収入",
        "income.support_benefits": "支援・給付",
        "income.pension": "年金収入",
        "income.investment": "投資収入",
        "income.rental": "賃貸収入",
        "income.asset_income": "資産収入",
        "income.other": "その他の収入",
    },
    "ko": {
        "expense.housing": "주거 및 공과금",
        "expense.housing.contribution": "가계 분담금",
        "expense.housing.rent": "임대료",
        "expense.housing.mortgage_property_charges": "주택담보대출 및 부동산 비용",
        "expense.housing.property_charges": "부동산 비용",
        "expense.housing.utilities": "공과금",
        "expense.housing.home_maintenance": "주택 유지보수",
        "expense.food": "식비",
        "expense.food.groceries": "식료품",
        "expense.food.dining_out": "외식",
        "expense.transport": "교통",
        "expense.health_wellbeing": "건강 및 웰빙",
        "expense.health_protection": "건강 및 보장",
        "expense.health_protection.medical_care": "의료 및 돌봄",
        "expense.health_protection.insurance": "보험",
        "expense.lifestyle": "생활",
        "expense.household_care": "가정 및 돌봄",
        "expense.household_care.childcare": "아동 돌봄",
        "expense.household_care.adult_care": "성인 돌봄",
        "expense.household_care.family_support": "가족 지원",
        "expense.household_care.pet_care": "반려동물 돌봄",
        "expense.education_development": "교육 및 자기계발",
        "expense.work_taxes": "업무 및 세금",
        "expense.work_taxes.business_costs": "사업 비용",
        "expense.work_taxes.taxes_professional_fees": "세금 및 전문가 수수료",
        "expense.property_costs": "부동산 운영비",
        "expense.bank_financial_fees": "은행 및 금융 수수료",
        "expense.other": "기타",
        "income.sources": "소득원",
        "income.salary_wages": "급여 및 임금",
        "income.support_part_time": "지원금 및 시간제 소득",
        "income.contract_gig": "계약 및 긱 소득",
        "income.business_revenue": "사업 수입",
        "income.support_benefits": "지원금 및 복지",
        "income.pension": "연금 소득",
        "income.investment": "투자 소득",
        "income.rental": "임대 소득",
        "income.asset_income": "자산 소득",
        "income.other": "기타 소득",
    },
}


_LOCALE_ORDER = ("zh-Hans", "zh-Hant", "es", "fr", "de", "pt", "ja", "ko")


def canonical_category_nodes() -> tuple[_CatalogNode, ...]:
    """Every canonical taxonomy node Vestry can seed, deduplicated by id."""

    nodes = (
        *_SHARED_SKELETON,
        _HOUSING_CONTRIBUTION,
        _MORTGAGE_PROPERTY_CHARGES,
        _PROPERTY_CHARGES,
        _HOME_MAINTENANCE,
        _EDUCATION_DEVELOPMENT,
        _SUPPORT_PART_TIME_INCOME,
        *_WORK_TAXES,
        _BUSINESS_REVENUE,
        _CONTRACT_GIG_INCOME,
        _SUPPORT_BENEFITS_INCOME,
        _HOUSEHOLD_CARE,
        *_HOUSEHOLD_CARE_BY_RESPONSIBILITY.values(),
        *_HEALTH_PROTECTION,
        _PENSION_INCOME,
        _PROPERTY_COSTS,
        _INVESTMENT_INCOME,
        _RENTAL_INCOME,
        _BANK_FINANCIAL_FEES,
        _ASSET_INCOME,
    )
    unique: dict[str, _CatalogNode] = {}
    for node in nodes:
        unique.setdefault(node.semantic_id, node)
    return tuple(unique.values())


def canonical_category_type(semantic_id: str) -> str:
    """Return the income/expense type of a canonical taxonomy node."""

    node = next(
        node
        for node in canonical_category_nodes()
        if node.semantic_id == semantic_id
    )
    return node.category_type


def canonical_category_paths(semantic_id: str) -> tuple[tuple[str, ...], ...]:
    """Localized root-to-leaf name paths for one canonical node, English first."""

    nodes_by_id = {node.semantic_id: node for node in canonical_category_nodes()}
    chain: list[_CatalogNode] = []
    current: _CatalogNode | None = nodes_by_id[semantic_id]
    while current is not None:
        chain.append(current)
        parent_id = current.parent_semantic_id
        current = nodes_by_id.get(parent_id) if parent_id else None
    chain.reverse()
    paths = [tuple(node.name for node in chain)]
    for locale in _LOCALE_ORDER:
        translations = _TRANSLATIONS[locale]
        paths.append(
            tuple(
                translations.get(node.semantic_id, node.name) for node in chain
            )
        )
    return tuple(dict.fromkeys(paths))


def _draft_id(semantic_id: str) -> str:
    return f"category-{semantic_id.replace('.', '-')}"


def recommended_categories_draft(
    *,
    profile_draft: Mapping[str, Any],
    accounts_draft: Mapping[str, Any],
    locale: str | None,
) -> dict[str, Any]:
    """Build a fresh, stable category tree from reviewed onboarding facts."""

    nodes = list(_SHARED_SKELETON)
    housing_status = profile_draft.get("housing_status")
    if housing_status in {"no_direct_cost", "other_shared"}:
        nodes = [
            _HOUSING_CONTRIBUTION
            if node.semantic_id == "expense.housing.rent"
            else node
            for node in nodes
        ]
    elif housing_status == "own_with_mortgage":
        nodes = [
            _MORTGAGE_PROPERTY_CHARGES
            if node.semantic_id == "expense.housing.rent"
            else node
            for node in nodes
        ]
    elif housing_status == "own_outright":
        nodes = [
            _PROPERTY_CHARGES if node.semantic_id == "expense.housing.rent" else node
            for node in nodes
        ]
    if housing_status in {"own_with_mortgage", "own_outright"}:
        utilities_index = next(
            index
            for index, node in enumerate(nodes)
            if node.semantic_id == "expense.housing.utilities"
        )
        nodes.insert(utilities_index + 1, _HOME_MAINTENANCE)
    if profile_draft.get("employment_status") == "student":
        nodes = [
            _SUPPORT_PART_TIME_INCOME
            if node.semantic_id == "income.salary_wages"
            else node
            for node in nodes
        ]
        income_index = next(
            index
            for index, node in enumerate(nodes)
            if node.semantic_id == "income.sources"
        )
        nodes.insert(income_index, _EDUCATION_DEVELOPMENT)
    if profile_draft.get("employment_status") == "freelance_contract":
        other_index = next(
            index
            for index, node in enumerate(nodes)
            if node.semantic_id == "expense.other"
        )
        nodes.insert(other_index, _WORK_TAXES[0])
        nodes = [
            _CONTRACT_GIG_INCOME if node.semantic_id == "income.salary_wages" else node
            for node in nodes
        ]
    if profile_draft.get("employment_status") == "self_employed":
        other_index = next(
            index
            for index, node in enumerate(nodes)
            if node.semantic_id == "expense.other"
        )
        nodes[other_index:other_index] = _WORK_TAXES
        nodes = [
            _BUSINESS_REVENUE if node.semantic_id == "income.salary_wages" else node
            for node in nodes
        ]
    if profile_draft.get("employment_status") == "not_working":
        nodes = [
            _SUPPORT_BENEFITS_INCOME
            if node.semantic_id == "income.salary_wages"
            else node
            for node in nodes
        ]
    if profile_draft.get("employment_status") == "retired":
        health_index = next(
            index
            for index, node in enumerate(nodes)
            if node.semantic_id == "expense.health_wellbeing"
        )
        nodes[health_index : health_index + 1] = _HEALTH_PROTECTION
        nodes = [
            _PENSION_INCOME if node.semantic_id == "income.salary_wages" else node
            for node in nodes
        ]
    responsibilities = profile_draft.get("household_responsibilities")
    if isinstance(responsibilities, list) and responsibilities:
        lifestyle_index = next(
            index
            for index, node in enumerate(nodes)
            if node.semantic_id == "expense.lifestyle"
        )
        care_nodes = [
            node
            for responsibility, node in _HOUSEHOLD_CARE_BY_RESPONSIBILITY.items()
            if responsibility in responsibilities
        ]
        nodes[lifestyle_index : lifestyle_index + 1] = [
            _HOUSEHOLD_CARE,
            *care_nodes,
        ]
    assets = profile_draft.get("off_ledger_assets")
    assets = assets if isinstance(assets, list) else []
    if "business_ownership" in assets and not any(
        node.semantic_id == "expense.work_taxes" for node in nodes
    ):
        other_index = next(
            index
            for index, node in enumerate(nodes)
            if node.semantic_id == "expense.other"
        )
        nodes[other_index:other_index] = _WORK_TAXES
    if "income_property" in assets:
        other_index = next(
            index
            for index, node in enumerate(nodes)
            if node.semantic_id == "expense.other"
        )
        nodes.insert(other_index, _PROPERTY_COSTS)
    income_index = next(
        index for index, node in enumerate(nodes) if node.semantic_id == "income.other"
    )
    asset_income_nodes = []
    if "investment_portfolio" in assets:
        asset_income_nodes.append(_INVESTMENT_INCOME)
    if "income_property" in assets:
        asset_income_nodes.append(_RENTAL_INCOME)
    if (
        "business_ownership" in assets
        and profile_draft.get("employment_status") != "self_employed"
    ):
        asset_income_nodes.append(_BUSINESS_REVENUE)
    if (
        "retirement_pension" in assets
        and profile_draft.get("employment_status") != "retired"
    ):
        asset_income_nodes.append(_PENSION_INCOME)
    nodes[income_index:income_index] = asset_income_nodes
    complex_mode = len(nodes) > 14
    direct_limit = 18 if complex_mode else 14
    if len(nodes) > direct_limit:
        nodes = [node for node in nodes if node.semantic_id != "expense.lifestyle"]
    if len(nodes) > direct_limit:
        nodes = [
            node for node in nodes if node.semantic_id != "expense.food.dining_out"
        ]
    if len(nodes) > direct_limit:
        care_children = {
            node.semantic_id
            for node in nodes
            if node.parent_semantic_id == "expense.household_care"
        }
        if len(care_children) > 1:
            nodes = [node for node in nodes if node.semantic_id not in care_children]
    if len(nodes) > direct_limit:
        optional_asset_income_ids = {
            "income.investment",
            "income.rental",
        }
        if profile_draft.get("employment_status") != "retired":
            optional_asset_income_ids.add("income.pension")
        if (
            "business_ownership" in assets
            and profile_draft.get("employment_status") != "self_employed"
        ):
            optional_asset_income_ids.add("income.business_revenue")
        present_asset_income_ids = {
            node.semantic_id
            for node in nodes
            if node.semantic_id in optional_asset_income_ids
        }
        if len(present_asset_income_ids) > 1:
            nodes = [
                node
                for node in nodes
                if node.semantic_id not in present_asset_income_ids
            ]
            income_index = next(
                index
                for index, node in enumerate(nodes)
                if node.semantic_id == "income.other"
            )
            nodes.insert(income_index, _ASSET_INCOME)
    if len(nodes) > direct_limit:
        nodes = [
            node for node in nodes if node.parent_semantic_id != "expense.work_taxes"
        ]
    if len(nodes) > direct_limit:
        nodes = [
            node
            for node in nodes
            if node.parent_semantic_id != "expense.health_protection"
        ]
    account_rows = [
        *(
            accounts_draft.get("cash_accounts")
            if isinstance(accounts_draft.get("cash_accounts"), list)
            else []
        ),
        *(
            accounts_draft.get("credit_cards")
            if isinstance(accounts_draft.get("credit_cards"), list)
            else []
        ),
    ]
    currencies = {
        str(row["currency_code"]).upper()
        for row in account_rows
        if isinstance(row, Mapping) and row.get("currency_code")
    }
    credit_cards = accounts_draft.get("credit_cards")
    has_account_complexity = len(currencies) > 1 or (
        isinstance(credit_cards, list) and len(credit_cards) > 1
    )
    if has_account_complexity and len(nodes) < direct_limit:
        other_index = next(
            index
            for index, node in enumerate(nodes)
            if node.semantic_id == "expense.other"
        )
        nodes.insert(other_index, _BANK_FINANCIAL_FEES)
    translations = _TRANSLATIONS.get(str(locale), {})
    rows = []
    for node in nodes:
        row: dict[str, Any] = {
            "draft_id": _draft_id(node.semantic_id),
            "semantic_id": node.semantic_id,
            "name": translations.get(node.semantic_id, node.name),
            "category_type": node.category_type,
        }
        if node.parent_semantic_id is not None:
            row["parent_draft_id"] = _draft_id(node.parent_semantic_id)
        rows.append(row)
    return {"hierarchy_mode": "multi", "categories": rows}


__all__ = [
    "canonical_category_nodes",
    "canonical_category_paths",
    "canonical_category_type",
    "recommended_categories_draft",
]
