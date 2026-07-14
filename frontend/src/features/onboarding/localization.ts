import type { OnboardingLocale } from './types'

export const ONBOARDING_LOCALES: Array<{
  value: OnboardingLocale
  label: string
  greeting: string
}> = [
  { value: 'en', label: 'English', greeting: 'Hello' },
  { value: 'zh-Hans', label: '简体中文', greeting: '你好' },
  { value: 'zh-Hant', label: '繁體中文', greeting: '你好' },
  { value: 'es', label: 'Español', greeting: 'Hola' },
  { value: 'fr', label: 'Français', greeting: 'Bonjour' },
  { value: 'de', label: 'Deutsch', greeting: 'Hallo' },
  { value: 'pt', label: 'Português', greeting: 'Olá' },
  { value: 'ja', label: '日本語', greeting: 'こんにちは' },
  { value: 'ko', label: '한국어', greeting: '안녕하세요' },
]

type OnboardingCopy = {
  start: string
  continue: string
  language: string
  chooseLanguage: string
  intro: string
  chatGuide: string
  placeholder: string
  formTitle: string
  aboutMe: string
  style: string
  goals: string
  accounts: string
  categories: string
  budget: string
  optional: string
  locked: string
  current: string
  preparing: string
  continueError: string
  fields: {
    preferredName: string
    age: string
    gender: string
    occupation: string
    language: string
    tone: string
    depth: string
    riskPosture: string
    goalTitle: string
    goalAmount: string
    currency: string
    targetDate: string
    accounts: string[]
    categories: string[]
    budget: string[]
  }
}

const COPY: Record<OnboardingLocale, OnboardingCopy> = {
  en: {
    start: 'Start',
    continue: 'Continue',
    language: 'Language',
    chooseLanguage: 'Choose your language',
    intro: 'Welcome to Vestry, your personal financial advisor.',
    chatGuide:
      'In the next conversation, we’ll gradually build your cash-flow baseline, personal profile, accounts, categories, and budget. Let’s start with the first question: what should I call you, and what currency do you normally use?',
    placeholder: 'Chat with me to complete your form…',
    formTitle: 'Your financial profile',
    aboutMe: 'About me',
    style: 'Style',
    goals: 'Goals',
    accounts: 'Accounts',
    categories: 'Categories',
    budget: 'Budget',
    optional: 'Optional',
    locked: 'Locked',
    current: 'Current item',
    preparing: 'preparing your workspace…',
    continueError: 'Could not continue. Please try again.',
    fields: {
      preferredName: 'Preferred name',
      age: 'Age',
      gender: 'Gender',
      occupation: 'Occupation',
      language: 'Language',
      tone: 'Tone',
      depth: 'Depth',
      riskPosture: 'Risk posture',
      goalTitle: 'Goal name',
      goalAmount: 'Target amount',
      currency: 'Currency',
      targetDate: 'Target date',
      accounts: ['Reporting currency', 'Account', 'Opening balance'],
      categories: ['Income categories', 'Expense categories'],
      budget: ['Monthly income', 'Fixed expenses', 'Savings target', 'Allocations'],
    },
  },
  'zh-Hans': {
    start: '开始',
    continue: '继续',
    language: '语言',
    chooseLanguage: '选择你的语言',
    intro: '欢迎来到 Vestry，你的私人理财顾问',
    chatGuide:
      '在接下来的聊天中，我们会逐步建立你的现金流基线、个人资料、账户、分类和预算。让我们从第一个问题开始：我该如何称呼你，你的常用货币是什么？',
    placeholder: '和我对话，完善表单…',
    formTitle: '你的财务资料',
    aboutMe: '关于我',
    style: '沟通风格',
    goals: '财务目标',
    accounts: '账户',
    categories: '分类',
    budget: '预算',
    optional: '可选',
    locked: '尚未开始',
    current: '回到当前项',
    preparing: '正在准备你的工作区…',
    continueError: '无法继续，请重试。',
    fields: {
      preferredName: '称呼',
      age: '年龄',
      gender: '性别',
      occupation: '职业',
      language: '语言',
      tone: '语气',
      depth: '解释深度',
      riskPosture: '风险偏好',
      goalTitle: '目标名称',
      goalAmount: '目标金额',
      currency: '币种',
      targetDate: '目标日期',
      accounts: ['报告币种', '账户', '期初余额'],
      categories: ['收入分类', '支出分类'],
      budget: ['每月收入', '固定支出', '储蓄目标', '预算分配'],
    },
  },
  'zh-Hant': {
    start: '開始',
    continue: '繼續',
    language: '語言',
    chooseLanguage: '選擇你的語言',
    intro: '歡迎來到 Vestry，你的私人理財顧問',
    chatGuide:
      '在接下來的聊天中，我們會逐步建立你的現金流基線、個人資料、帳戶、分類和預算。讓我們從第一個問題開始：我該如何稱呼你，你的常用貨幣是什麼？',
    placeholder: '和我對話，完善表單…',
    formTitle: '你的財務資料',
    aboutMe: '關於我',
    style: '溝通風格',
    goals: '財務目標',
    accounts: '帳戶',
    categories: '分類',
    budget: '預算',
    optional: '可選',
    locked: '尚未開始',
    current: '回到目前項目',
    preparing: '正在準備你的工作區…',
    continueError: '無法繼續，請重試。',
    fields: {
      preferredName: '稱呼',
      age: '年齡',
      gender: '性別',
      occupation: '職業',
      language: '語言',
      tone: '語氣',
      depth: '解釋深度',
      riskPosture: '風險偏好',
      goalTitle: '目標名稱',
      goalAmount: '目標金額',
      currency: '幣種',
      targetDate: '目標日期',
      accounts: ['報告幣種', '帳戶', '期初餘額'],
      categories: ['收入分類', '支出分類'],
      budget: ['每月收入', '固定支出', '儲蓄目標', '預算分配'],
    },
  },
  es: {
    start: 'Comenzar',
    continue: 'Continuar',
    language: 'Idioma',
    chooseLanguage: 'Elige tu idioma',
    intro: 'Te damos la bienvenida a Vestry, tu asesor financiero personal.',
    chatGuide:
      'Cuéntame tu situación con tus propias palabras. Durante la conversación crearé tu base de flujo de caja, perfil personal, cuentas, categorías, presupuesto y revisión final.',
    placeholder: 'Conversa conmigo para completar el formulario…',
    formTitle: 'Tu perfil financiero',
    aboutMe: 'Sobre mí',
    style: 'Estilo',
    goals: 'Objetivos',
    accounts: 'Cuentas',
    categories: 'Categorías',
    budget: 'Presupuesto',
    optional: 'Opcional',
    locked: 'Bloqueado',
    current: 'Volver al campo actual',
    preparing: 'preparando tu espacio…',
    continueError: 'No se pudo continuar. Inténtalo de nuevo.',
    fields: {
      preferredName: 'Nombre preferido',
      age: 'Edad',
      gender: 'Género',
      occupation: 'Profesión',
      language: 'Idioma',
      tone: 'Tono',
      depth: 'Profundidad',
      riskPosture: 'Perfil de riesgo',
      goalTitle: 'Nombre del objetivo',
      goalAmount: 'Importe objetivo',
      currency: 'Moneda',
      targetDate: 'Fecha objetivo',
      accounts: ['Moneda de reporte', 'Cuenta', 'Saldo inicial'],
      categories: ['Ingresos', 'Gastos'],
      budget: ['Ingreso mensual', 'Gastos fijos', 'Meta de ahorro', 'Asignaciones'],
    },
  },
  fr: {
    start: 'Commencer',
    continue: 'Continuer',
    language: 'Langue',
    chooseLanguage: 'Choisissez votre langue',
    intro: 'Bienvenue chez Vestry, votre conseiller financier personnel.',
    chatGuide:
      'Parlez-moi de votre situation avec vos propres mots. Au fil de la conversation, je construirai votre base de trésorerie, votre profil, vos comptes, vos catégories, votre budget et la vérification finale.',
    placeholder: 'Échangez avec moi pour compléter le formulaire…',
    formTitle: 'Votre profil financier',
    aboutMe: 'À propos',
    style: 'Style',
    goals: 'Objectifs',
    accounts: 'Comptes',
    categories: 'Catégories',
    budget: 'Budget',
    optional: 'Facultatif',
    locked: 'Verrouillé',
    current: 'Revenir au champ actuel',
    preparing: 'préparation de votre espace…',
    continueError: 'Impossible de continuer. Veuillez réessayer.',
    fields: {
      preferredName: 'Nom usuel',
      age: 'Âge',
      gender: 'Genre',
      occupation: 'Métier',
      language: 'Langue',
      tone: 'Ton',
      depth: 'Niveau de détail',
      riskPosture: 'Profil de risque',
      goalTitle: 'Nom de l’objectif',
      goalAmount: 'Montant cible',
      currency: 'Devise',
      targetDate: 'Date cible',
      accounts: ['Devise de référence', 'Compte', 'Solde initial'],
      categories: ['Revenus', 'Dépenses'],
      budget: ['Revenu mensuel', 'Dépenses fixes', 'Objectif d’épargne', 'Allocations'],
    },
  },
  de: {
    start: 'Starten',
    continue: 'Weiter',
    language: 'Sprache',
    chooseLanguage: 'Wähle deine Sprache',
    intro: 'Willkommen bei Vestry, deinem persönlichen Finanzberater.',
    chatGuide:
      'Erzähle mir in deinen eigenen Worten von deiner Situation. Im Gespräch erstelle ich deine Cashflow-Basis, dein persönliches Profil, deine Konten, Kategorien, dein Budget und die abschließende Prüfung.',
    placeholder: 'Vervollständige das Formular im Gespräch mit mir…',
    formTitle: 'Dein Finanzprofil',
    aboutMe: 'Über mich',
    style: 'Stil',
    goals: 'Ziele',
    accounts: 'Konten',
    categories: 'Kategorien',
    budget: 'Budget',
    optional: 'Optional',
    locked: 'Gesperrt',
    current: 'Zum aktuellen Feld',
    preparing: 'Arbeitsbereich wird vorbereitet…',
    continueError: 'Fortfahren nicht möglich. Bitte erneut versuchen.',
    fields: {
      preferredName: 'Anrede',
      age: 'Alter',
      gender: 'Geschlecht',
      occupation: 'Beruf',
      language: 'Sprache',
      tone: 'Ton',
      depth: 'Detailtiefe',
      riskPosture: 'Risikoprofil',
      goalTitle: 'Zielname',
      goalAmount: 'Zielbetrag',
      currency: 'Währung',
      targetDate: 'Zieldatum',
      accounts: ['Berichtswährung', 'Konto', 'Anfangssaldo'],
      categories: ['Einnahmen', 'Ausgaben'],
      budget: ['Monatliches Einkommen', 'Fixkosten', 'Sparziel', 'Verteilung'],
    },
  },
  pt: {
    start: 'Começar',
    continue: 'Continuar',
    language: 'Idioma',
    chooseLanguage: 'Escolha seu idioma',
    intro: 'Boas-vindas à Vestry, sua consultora financeira pessoal.',
    chatGuide:
      'Conte-me sobre sua situação com suas próprias palavras. Durante a conversa, vou montar sua base de fluxo de caixa, perfil pessoal, contas, categorias, orçamento e revisão final.',
    placeholder: 'Converse comigo para completar o formulário…',
    formTitle: 'Seu perfil financeiro',
    aboutMe: 'Sobre mim',
    style: 'Estilo',
    goals: 'Metas',
    accounts: 'Contas',
    categories: 'Categorias',
    budget: 'Orçamento',
    optional: 'Opcional',
    locked: 'Bloqueado',
    current: 'Voltar ao campo atual',
    preparing: 'preparando seu espaço…',
    continueError: 'Não foi possível continuar. Tente novamente.',
    fields: {
      preferredName: 'Como chamar',
      age: 'Idade',
      gender: 'Gênero',
      occupation: 'Profissão',
      language: 'Idioma',
      tone: 'Tom',
      depth: 'Profundidade',
      riskPosture: 'Perfil de risco',
      goalTitle: 'Nome da meta',
      goalAmount: 'Valor da meta',
      currency: 'Moeda',
      targetDate: 'Data-alvo',
      accounts: ['Moeda de reporte', 'Conta', 'Saldo inicial'],
      categories: ['Receitas', 'Despesas'],
      budget: ['Renda mensal', 'Despesas fixas', 'Meta de poupança', 'Alocações'],
    },
  },
  ja: {
    start: '始める',
    continue: '続ける',
    language: '言語',
    chooseLanguage: '言語を選択',
    intro: 'あなた専属のファイナンシャルアドバイザー、Vestryへようこそ。',
    chatGuide:
      'あなたの状況を自分の言葉で教えてください。会話を通じて、キャッシュフローの基準、プロフィール、口座、カテゴリー、予算、最終確認を順に作成します。',
    placeholder: '私と対話しながらフォームを完成させましょう…',
    formTitle: 'あなたの財務プロフィール',
    aboutMe: '私について',
    style: 'スタイル',
    goals: '目標',
    accounts: '口座',
    categories: 'カテゴリー',
    budget: '予算',
    optional: '任意',
    locked: 'ロック中',
    current: '現在の項目へ',
    preparing: '準備中です…',
    continueError: '続行できませんでした。もう一度お試しください。',
    fields: {
      preferredName: '呼び方',
      age: '年齢',
      gender: '性別',
      occupation: '職業',
      language: '言語',
      tone: '口調',
      depth: '説明の深さ',
      riskPosture: 'リスク姿勢',
      goalTitle: '目標名',
      goalAmount: '目標金額',
      currency: '通貨',
      targetDate: '目標日',
      accounts: ['報告通貨', '口座', '開始残高'],
      categories: ['収入分類', '支出分類'],
      budget: ['月収', '固定費', '貯蓄目標', '配分'],
    },
  },
  ko: {
    start: '시작',
    continue: '계속',
    language: '언어',
    chooseLanguage: '언어를 선택하세요',
    intro: '개인 재무 상담가 Vestry에 오신 것을 환영합니다.',
    chatGuide:
      '본인의 상황을 편하게 말해 주세요. 대화를 통해 현금 흐름 기준, 개인 프로필, 계좌, 카테고리, 예산, 최종 검토를 순서대로 구성하겠습니다.',
    placeholder: '저와 대화하며 양식을 완성해 주세요…',
    formTitle: '나의 재정 프로필',
    aboutMe: '내 정보',
    style: '스타일',
    goals: '목표',
    accounts: '계좌',
    categories: '카테고리',
    budget: '예산',
    optional: '선택',
    locked: '잠김',
    current: '현재 항목으로',
    preparing: '작업 공간을 준비하는 중…',
    continueError: '계속할 수 없습니다. 다시 시도해 주세요.',
    fields: {
      preferredName: '호칭',
      age: '나이',
      gender: '성별',
      occupation: '직업',
      language: '언어',
      tone: '말투',
      depth: '설명 깊이',
      riskPosture: '위험 성향',
      goalTitle: '목표 이름',
      goalAmount: '목표 금액',
      currency: '통화',
      targetDate: '목표 날짜',
      accounts: ['보고 통화', '계좌', '기초 잔액'],
      categories: ['수입 카테고리', '지출 카테고리'],
      budget: ['월 소득', '고정 지출', '저축 목표', '배분'],
    },
  },
}

export function onboardingCopy(locale: OnboardingLocale | null | undefined): OnboardingCopy {
  return COPY[locale ?? 'en'] ?? COPY.en
}

export function detectOnboardingLocale(language = navigator.language): OnboardingLocale {
  const normalized = language.toLowerCase()
  if (
    normalized.startsWith('zh-tw') ||
    normalized.startsWith('zh-hk') ||
    normalized.includes('hant')
  )
    return 'zh-Hant'
  if (normalized.startsWith('zh')) return 'zh-Hans'
  const base = normalized.split('-')[0] as OnboardingLocale
  return ONBOARDING_LOCALES.some((item) => item.value === base) ? base : 'en'
}
