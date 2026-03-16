/**
 * Ledger Settings Page
 *
 * Edit ledgers, accounts, categories. Minimal typographic layout.
 */

import {
  useCreateAccountAccountsPost,
  useCreateCategoryCategoriesPost,
  useCreateLedgerLedgersPost,
  useDeleteAccountAccountsAccountIdDelete,
  useDeleteCategoryCategoriesCategoryIdDelete,
  useListAccountsAccountsGet,
  useListCategoriesCategoriesGet,
  useListLedgersLedgersGet,
  useUpdateAccountAccountsAccountIdPut,
  useUpdateCategoryCategoriesCategoryIdPatch,
  useUpdateLedgerLedgersLedgerIdPatch,
} from '@/shared/api'
import type { AccountResponse, CategoryResponse, LedgerResponse } from '@/shared/api'
import { useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { ChevronDown, ChevronRight, FolderTree, Plus, Wallet, X } from 'lucide-react'
import { useId, useState } from 'react'

const CURRENCIES = ['HKD', 'USD', 'CNY', 'JPY', 'EUR', 'GBP'] as const
const ACCOUNT_TYPES = [
  { value: 'asset', label: '资产' },
  { value: 'liability', label: '负债' },
  { value: 'expense', label: '支出' },
  { value: 'income', label: '收入' },
] as const

function getLedgerCreatedAtMs(createdAt: string | null | undefined): number {
  const timestamp = Date.parse(createdAt ?? '')
  return Number.isNaN(timestamp) ? Number.POSITIVE_INFINITY : timestamp
}

function getCanonicalLedger(ledgers: LedgerResponse[]): LedgerResponse | null {
  return ledgers.reduce<LedgerResponse | null>((canonical, ledger) => {
    if (canonical === null) return ledger
    return getLedgerCreatedAtMs(ledger.created_at) < getLedgerCreatedAtMs(canonical.created_at)
      ? ledger
      : canonical
  }, null)
}

function getErrorMessage(error: unknown): string {
  if (error instanceof Error && error.message.trim()) {
    return error.message
  }
  return '请求失败，请稍后重试'
}

function Section({
  title,
  icon: Icon,
  children,
  defaultOpen = true,
}: {
  title: string
  icon: React.ComponentType<{ className?: string }>
  children: React.ReactNode
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <section className="mb-16">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="flex items-center gap-3 w-full text-left mb-6 group"
      >
        {open ? (
          <ChevronDown className="w-5 h-5 text-zinc-400 group-hover:text-zinc-900" />
        ) : (
          <ChevronRight className="w-5 h-5 text-zinc-400 group-hover:text-zinc-900" />
        )}
        <Icon className="w-5 h-5 text-zinc-400" />
        <h2 className="text-2xl font-light tracking-tight text-zinc-900">{title}</h2>
      </button>
      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="overflow-hidden"
          >
            {children}
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  )
}

function Modal({
  title,
  onClose,
  children,
}: {
  title: string
  onClose: () => void
  children: React.ReactNode
}) {
  return (
    <>
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        onClick={onClose}
        className="fixed inset-0 bg-white/80 backdrop-blur-sm z-40"
      />
      <motion.div
        initial={{ opacity: 0, scale: 0.95, y: 20 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.95, y: 20 }}
        transition={{ type: 'spring', damping: 25, stiffness: 300 }}
        className="fixed top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-lg bg-white shadow-2xl z-50 p-8 rounded-2xl border border-zinc-100 max-h-[90vh] overflow-y-auto"
      >
        <div className="flex justify-between items-center mb-8">
          <h2 className="text-2xl font-light tracking-tight text-zinc-900">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            className="text-zinc-400 hover:text-zinc-900 transition-colors p-2 -mr-2"
          >
            <X className="w-5 h-5" />
          </button>
        </div>
        {children}
      </motion.div>
    </>
  )
}

export function LedgerSettingsPage() {
  const queryClient = useQueryClient()
  const [ledgerModal, setLedgerModal] = useState<'create' | LedgerResponse | null>(null)
  const [accountModal, setAccountModal] = useState<'create' | AccountResponse | null>(null)
  const [categoryModal, setCategoryModal] = useState<'create' | CategoryResponse | null>(null)

  const { data: ledgersRes } = useListLedgersLedgersGet()
  const ledgers: LedgerResponse[] =
    ledgersRes && 'items' in ledgersRes && Array.isArray(ledgersRes.items) ? ledgersRes.items : []
  const canonicalLedger = getCanonicalLedger(ledgers)

  const { data: accountsRes } = useListAccountsAccountsGet()
  const { data: categoriesRes } = useListCategoriesCategoriesGet()

  const accounts: AccountResponse[] =
    accountsRes && 'data' in accountsRes && Array.isArray(accountsRes.data) ? accountsRes.data : []
  const categories: CategoryResponse[] =
    categoriesRes && 'items' in categoriesRes && Array.isArray(categoriesRes.items)
      ? categoriesRes.items
      : []

  const createLedger = useCreateLedgerLedgersPost()
  const updateLedger = useUpdateLedgerLedgersLedgerIdPatch()

  const createAccount = useCreateAccountAccountsPost()
  const updateAccount = useUpdateAccountAccountsAccountIdPut()
  const deleteAccount = useDeleteAccountAccountsAccountIdDelete()

  const createCategory = useCreateCategoryCategoriesPost()
  const updateCategory = useUpdateCategoryCategoriesCategoryIdPatch()
  const deleteCategory = useDeleteCategoryCategoriesCategoryIdDelete()

  return (
    <div className="min-h-screen bg-white text-zinc-900 font-sans selection:bg-zinc-900 selection:text-white">
      <main className="pt-[120px] pb-24 px-8 lg:px-16 min-h-screen relative">
        <div className="fixed inset-0 bg-noise opacity-50 pointer-events-none z-0" />
        <div className="max-w-4xl mx-auto relative z-10">
          <header className="mb-16">
            <h1 className="text-5xl lg:text-7xl font-light tracking-tighter text-zinc-900 mb-4">
              Ledger Setup
            </h1>
            <p className="text-zinc-500 font-light text-lg">
              Canonical ledger · 账户 · 分类 · 币种
            </p>
          </header>

          <div className="w-full h-px bg-zinc-100 mb-12" />

          <Section title="账本 Ledger" icon={Wallet} defaultOpen={true}>
            {!canonicalLedger ? (
              <div className="rounded-2xl border border-zinc-100 p-6">
                <p className="text-zinc-500 font-light mb-4">尚未初始化 canonical ledger。</p>
                <button
                  type="button"
                  onClick={() => setLedgerModal('create')}
                  className="inline-flex items-center gap-2 px-4 py-2 text-xs uppercase tracking-wider text-zinc-500 hover:text-zinc-900 border border-zinc-200 rounded-full hover:border-zinc-400 transition-colors"
                >
                  <Plus className="w-4 h-4" />
                  初始化账本
                </button>
              </div>
            ) : (
              <div className="space-y-4">
                <div className="flex items-center justify-between py-4 px-4 border border-zinc-100 rounded-lg hover:border-zinc-200 transition-colors group">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-medium text-zinc-900">{canonicalLedger.name}</span>
                      <span className="text-[11px] uppercase tracking-[0.2em] text-zinc-400">
                        canonical
                      </span>
                    </div>
                    <span className="text-zinc-400 text-sm">{canonicalLedger.base_currency}</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setLedgerModal(canonicalLedger)}
                    className="text-xs uppercase tracking-wider text-zinc-500 hover:text-zinc-900"
                  >
                    编辑
                  </button>
                </div>
                {ledgers.length > 1 && (
                  <p className="text-sm text-zinc-500 font-light leading-6">
                    检测到 {ledgers.length - 1} 个历史
                    ledger。日常账户、分类、交易与订阅流量已经固定 走 canonical ledger；其余 ledger
                    仅保留作历史迁移痕迹。
                  </p>
                )}
              </div>
            )}
          </Section>

          {/* Accounts */}
          <Section title="账户 Accounts" icon={Wallet}>
            <div className="flex justify-end mb-4">
              <button
                type="button"
                onClick={() => setAccountModal('create')}
                disabled={!canonicalLedger}
                className="flex items-center gap-2 px-4 py-2 text-xs uppercase tracking-wider text-zinc-500 hover:text-zinc-900 border border-zinc-200 rounded-full hover:border-zinc-400 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <Plus className="w-4 h-4" />
                新建账户
              </button>
            </div>
            <div className="space-y-4">
              {ACCOUNT_TYPES.map(({ value, label }) => {
                const items = accounts.filter((a: AccountResponse) => a.type === value)
                if (items.length === 0) return null
                return (
                  <div key={value}>
                    <h3 className="text-xs uppercase tracking-wider text-zinc-400 mb-2">{label}</h3>
                    <div className="space-y-2">
                      {items.map((a: AccountResponse) => (
                        <div
                          key={a.id}
                          className="flex items-center justify-between py-3 px-4 border border-zinc-100 rounded-lg hover:border-zinc-200 transition-colors group"
                        >
                          <div>
                            <span className="font-medium text-zinc-900">{a.name}</span>
                            <span className="ml-2 text-zinc-400 text-sm">
                              {a.currency_code} · {a.current_balance.toLocaleString()}
                            </span>
                          </div>
                          <div className="flex gap-2 opacity-0 group-hover:opacity-100 transition-opacity">
                            <button
                              type="button"
                              onClick={() => setAccountModal(a)}
                              className="text-xs uppercase tracking-wider text-zinc-500 hover:text-zinc-900"
                            >
                              编辑
                            </button>
                            <button
                              type="button"
                              onClick={async () => {
                                if (confirm(`确定删除账户「${a.name}」？`)) {
                                  try {
                                    await deleteAccount.mutateAsync({ accountId: a.id })
                                  } catch (error) {
                                    alert(getErrorMessage(error))
                                  }
                                }
                              }}
                              className="text-xs uppercase tracking-wider text-red-500 hover:text-red-700"
                            >
                              删除
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )
              })}
              {accounts.length === 0 && (
                <p className="text-zinc-400 font-light py-8 text-center">暂无账户</p>
              )}
            </div>
          </Section>

          {/* Categories */}
          <Section title="分类 Categories" icon={FolderTree}>
            <div className="flex justify-end mb-4">
              <button
                type="button"
                onClick={() => setCategoryModal('create')}
                disabled={!canonicalLedger}
                className="flex items-center gap-2 px-4 py-2 text-xs uppercase tracking-wider text-zinc-500 hover:text-zinc-900 border border-zinc-200 rounded-full hover:border-zinc-400 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <Plus className="w-4 h-4" />
                新建分类
              </button>
            </div>
            <div className="space-y-2">
              {categories.map((c) => (
                <div
                  key={c.id}
                  className="flex items-center justify-between py-3 px-4 border border-zinc-100 rounded-lg hover:border-zinc-200 transition-colors group"
                >
                  <div className="flex items-center gap-2">
                    {c.parent_id && <span className="text-zinc-300">└</span>}
                    <span className="font-medium text-zinc-900">{c.name}</span>
                    <span className="text-zinc-400 text-sm">{c.type}</span>
                  </div>
                  <div className="flex gap-2 opacity-0 group-hover:opacity-100 transition-opacity">
                    <button
                      type="button"
                      onClick={() => setCategoryModal(c)}
                      className="text-xs uppercase tracking-wider text-zinc-500 hover:text-zinc-900"
                    >
                      编辑
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        if (confirm(`确定删除分类「${c.name}」？`)) {
                          await deleteCategory.mutateAsync({ categoryId: c.id })
                        }
                      }}
                      className="text-xs uppercase tracking-wider text-red-500 hover:text-red-700"
                    >
                      删除
                    </button>
                  </div>
                </div>
              ))}
              {categories.length === 0 && (
                <p className="text-zinc-400 font-light py-8 text-center">暂无分类</p>
              )}
            </div>
          </Section>
        </div>
      </main>

      {/* Ledger Modal */}
      <AnimatePresence>
        {ledgerModal && (
          <Modal
            title={ledgerModal === 'create' ? '新建账本' : '编辑账本'}
            onClose={() => setLedgerModal(null)}
          >
            <LedgerForm
              ledger={ledgerModal === 'create' ? null : ledgerModal}
              onSubmit={async (data) => {
                if (ledgerModal === 'create') {
                  await createLedger.mutateAsync({
                    data: { name: data.name, base_currency: data.baseCurrency },
                  })
                } else {
                  await updateLedger.mutateAsync({
                    ledgerId: ledgerModal.id,
                    data: { name: data.name, base_currency: data.baseCurrency },
                  })
                }
                queryClient.invalidateQueries({ queryKey: ['/ledgers'] })
                setLedgerModal(null)
              }}
              onCancel={() => setLedgerModal(null)}
            />
          </Modal>
        )}
      </AnimatePresence>

      {/* Account Modal */}
      <AnimatePresence>
        {accountModal && canonicalLedger && (
          <Modal
            title={accountModal === 'create' ? '新建账户' : '编辑账户'}
            onClose={() => setAccountModal(null)}
          >
            <AccountForm
              account={accountModal === 'create' ? null : accountModal}
              onSubmit={async (data) => {
                try {
                  if (accountModal === 'create') {
                    await createAccount.mutateAsync({
                      data: {
                        name: data.name,
                        account_type: data.accountType,
                        currency_code: data.currencyCode,
                        opening_balance: data.openingBalance,
                        include_net_worth: data.includeNetWorth,
                        notes: data.notes,
                      },
                    })
                  } else {
                    await updateAccount.mutateAsync({
                      accountId: accountModal.id,
                      data: {
                        name: data.name,
                        account_role: data.accountType,
                        currency_code: data.currencyCode,
                        include_net_worth: data.includeNetWorth,
                        notes: data.notes,
                      },
                    })
                  }
                  queryClient.invalidateQueries({ queryKey: ['/accounts/'] })
                  setAccountModal(null)
                } catch (error) {
                  alert(getErrorMessage(error))
                }
              }}
              onCancel={() => setAccountModal(null)}
            />
          </Modal>
        )}
      </AnimatePresence>

      {/* Category Modal */}
      <AnimatePresence>
        {categoryModal && canonicalLedger && (
          <Modal
            title={categoryModal === 'create' ? '新建分类' : '编辑分类'}
            onClose={() => setCategoryModal(null)}
          >
            <CategoryForm
              category={categoryModal === 'create' ? null : categoryModal}
              categories={categories}
              onSubmit={async (data) => {
                if (categoryModal === 'create') {
                  await createCategory.mutateAsync({
                    data: {
                      name: data.name,
                      category_type: data.categoryType,
                      parent_id: data.parentId || null,
                      notes: data.notes ?? undefined,
                    },
                  })
                } else {
                  await updateCategory.mutateAsync({
                    categoryId: categoryModal.id,
                    data: {
                      name: data.name,
                      category_type: data.categoryType,
                      parent_id: data.parentId ?? null,
                      notes: data.notes ?? undefined,
                    },
                  })
                }
                queryClient.invalidateQueries({ queryKey: ['/categories'] })
                setCategoryModal(null)
              }}
              onCancel={() => setCategoryModal(null)}
            />
          </Modal>
        )}
      </AnimatePresence>
    </div>
  )
}

function LedgerForm({
  ledger,
  onSubmit,
  onCancel,
}: {
  ledger: LedgerResponse | null
  onSubmit: (data: { name: string; baseCurrency: string }) => void
  onCancel: () => void
}) {
  const [name, setName] = useState(ledger?.name ?? '')
  const [baseCurrency, setBaseCurrency] = useState(ledger?.base_currency ?? 'HKD')
  const nameInputId = useId()
  const baseCurrencyInputId = useId()

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!name.trim()) return
        onSubmit({ name: name.trim(), baseCurrency })
      }}
      className="space-y-6"
    >
      <div>
        <label
          htmlFor={nameInputId}
          className="block text-xs uppercase tracking-wider text-zinc-400 mb-2"
        >
          名称
        </label>
        <input
          id={nameInputId}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="My Ledger"
          required
          className="w-full px-4 py-3 border border-zinc-200 rounded-lg bg-white text-zinc-900 font-light focus:border-zinc-900 focus:outline-none"
        />
      </div>
      <div>
        <label
          htmlFor={baseCurrencyInputId}
          className="block text-xs uppercase tracking-wider text-zinc-400 mb-2"
        >
          基准币种
        </label>
        <select
          id={baseCurrencyInputId}
          value={baseCurrency}
          onChange={(e) => setBaseCurrency(e.target.value)}
          className="w-full px-4 py-3 border border-zinc-200 rounded-lg bg-white text-zinc-900 font-light focus:border-zinc-900 focus:outline-none"
        >
          {CURRENCIES.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      </div>
      <div className="flex gap-3 pt-4">
        <button
          type="button"
          onClick={onCancel}
          className="flex-1 px-4 py-3 border border-zinc-200 rounded-lg text-zinc-600 hover:bg-zinc-50 transition-colors"
        >
          取消
        </button>
        <button
          type="submit"
          className="flex-1 px-4 py-3 bg-zinc-900 text-white rounded-lg hover:bg-zinc-800 transition-colors"
        >
          保存
        </button>
      </div>
    </form>
  )
}

function AccountForm({
  account,
  onSubmit,
  onCancel,
}: {
  account: AccountResponse | null
  onSubmit: (data: {
    name: string
    accountType: string
    currencyCode: string
    openingBalance?: number
    includeNetWorth?: boolean
    notes?: string
  }) => void
  onCancel: () => void
}) {
  const [name, setName] = useState(account?.name ?? '')
  const [accountType, setAccountType] = useState(account?.type ?? 'asset')
  const [currencyCode, setCurrencyCode] = useState(account?.currency_code ?? 'HKD')
  const [openingBalance, setOpeningBalance] = useState(
    account ? String(account.current_balance) : '0'
  )
  const [includeNetWorth, setIncludeNetWorth] = useState(account?.include_net_worth ?? true)
  const [notes, setNotes] = useState(account?.notes ?? '')
  const nameInputId = useId()
  const typeInputId = useId()
  const currencyInputId = useId()
  const openingBalanceInputId = useId()
  const notesInputId = useId()

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!name.trim()) return
        onSubmit({
          name: name.trim(),
          accountType,
          currencyCode,
          openingBalance: Number.parseFloat(openingBalance) || 0,
          includeNetWorth,
          notes: notes || undefined,
        })
      }}
      className="space-y-6"
    >
      <div>
        <label
          htmlFor={nameInputId}
          className="block text-xs uppercase tracking-wider text-zinc-400 mb-2"
        >
          名称
        </label>
        <input
          id={nameInputId}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Cash / 现金"
          required
          className="w-full px-4 py-3 border border-zinc-200 rounded-lg bg-white text-zinc-900 font-light focus:border-zinc-900 focus:outline-none"
        />
      </div>
      <div>
        <label
          htmlFor={typeInputId}
          className="block text-xs uppercase tracking-wider text-zinc-400 mb-2"
        >
          类型
        </label>
        <select
          id={typeInputId}
          value={accountType}
          onChange={(e) => setAccountType(e.target.value)}
          className="w-full px-4 py-3 border border-zinc-200 rounded-lg bg-white text-zinc-900 font-light focus:border-zinc-900 focus:outline-none"
        >
          {ACCOUNT_TYPES.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      <div>
        <label
          htmlFor={currencyInputId}
          className="block text-xs uppercase tracking-wider text-zinc-400 mb-2"
        >
          币种
        </label>
        <select
          id={currencyInputId}
          value={currencyCode}
          onChange={(e) => setCurrencyCode(e.target.value)}
          className="w-full px-4 py-3 border border-zinc-200 rounded-lg bg-white text-zinc-900 font-light focus:border-zinc-900 focus:outline-none"
        >
          {CURRENCIES.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      </div>
      {!account && (
        <div>
          <label
            htmlFor={openingBalanceInputId}
            className="block text-xs uppercase tracking-wider text-zinc-400 mb-2"
          >
            初始余额
          </label>
          <input
            id={openingBalanceInputId}
            type="text"
            value={openingBalance}
            onChange={(e) => setOpeningBalance(e.target.value)}
            placeholder="0"
            className="w-full px-4 py-3 border border-zinc-200 rounded-lg bg-white text-zinc-900 font-light focus:border-zinc-900 focus:outline-none"
          />
        </div>
      )}
      <div className="flex items-center gap-2">
        <input
          type="checkbox"
          id="include-net-worth"
          checked={includeNetWorth}
          onChange={(e) => setIncludeNetWorth(e.target.checked)}
          className="rounded border-zinc-300"
        />
        <label htmlFor="include-net-worth" className="text-sm text-zinc-600">
          计入净资产
        </label>
      </div>
      <div>
        <label
          htmlFor={notesInputId}
          className="block text-xs uppercase tracking-wider text-zinc-400 mb-2"
        >
          备注
        </label>
        <textarea
          id={notesInputId}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder="可选"
          rows={2}
          className="w-full px-4 py-3 border border-zinc-200 rounded-lg bg-white text-zinc-900 font-light focus:border-zinc-900 focus:outline-none resize-none"
        />
      </div>
      <div className="flex gap-3 pt-4">
        <button
          type="button"
          onClick={onCancel}
          className="flex-1 px-4 py-3 border border-zinc-200 rounded-lg text-zinc-600 hover:bg-zinc-50 transition-colors"
        >
          取消
        </button>
        <button
          type="submit"
          className="flex-1 px-4 py-3 bg-zinc-900 text-white rounded-lg hover:bg-zinc-800 transition-colors"
        >
          保存
        </button>
      </div>
    </form>
  )
}

function CategoryForm({
  category,
  categories,
  onSubmit,
  onCancel,
}: {
  category: CategoryResponse | null
  categories: CategoryResponse[]
  onSubmit: (data: {
    name: string
    categoryType: 'income' | 'expense'
    parentId?: string | null
    notes?: string
  }) => void
  onCancel: () => void
}) {
  const [name, setName] = useState(category?.name ?? '')
  const [categoryType, setCategoryType] = useState<'income' | 'expense'>(
    (category?.type as 'income' | 'expense') ?? 'expense'
  )
  const [parentId, setParentId] = useState<string | ''>(category?.parent_id ?? '')
  const [notes, setNotes] = useState(category?.notes ?? '')
  const nameInputId = useId()
  const typeInputId = useId()
  const parentInputId = useId()
  const notesInputId = useId()

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!name.trim()) return
        onSubmit({
          name: name.trim(),
          categoryType,
          parentId: parentId || undefined,
          notes: notes || undefined,
        })
      }}
      className="space-y-6"
    >
      <div>
        <label
          htmlFor={nameInputId}
          className="block text-xs uppercase tracking-wider text-zinc-400 mb-2"
        >
          名称
        </label>
        <input
          id={nameInputId}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Food / 餐饮"
          required
          className="w-full px-4 py-3 border border-zinc-200 rounded-lg bg-white text-zinc-900 font-light focus:border-zinc-900 focus:outline-none"
        />
      </div>
      <div>
        <label
          htmlFor={typeInputId}
          className="block text-xs uppercase tracking-wider text-zinc-400 mb-2"
        >
          类型
        </label>
        <select
          id={typeInputId}
          value={categoryType}
          onChange={(e) => setCategoryType(e.target.value as 'income' | 'expense')}
          className="w-full px-4 py-3 border border-zinc-200 rounded-lg bg-white text-zinc-900 font-light focus:border-zinc-900 focus:outline-none"
        >
          <option value="expense">支出</option>
          <option value="income">收入</option>
        </select>
      </div>
      <div>
        <label
          htmlFor={parentInputId}
          className="block text-xs uppercase tracking-wider text-zinc-400 mb-2"
        >
          父分类
        </label>
        <select
          id={parentInputId}
          value={parentId}
          onChange={(e) => setParentId(e.target.value)}
          className="w-full px-4 py-3 border border-zinc-200 rounded-lg bg-white text-zinc-900 font-light focus:border-zinc-900 focus:outline-none"
        >
          <option value="">无（顶级）</option>
          {categories
            .filter((c) => c.id !== category?.id)
            .map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
        </select>
      </div>
      <div>
        <label
          htmlFor={notesInputId}
          className="block text-xs uppercase tracking-wider text-zinc-400 mb-2"
        >
          备注
        </label>
        <textarea
          id={notesInputId}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder="可选"
          rows={2}
          className="w-full px-4 py-3 border border-zinc-200 rounded-lg bg-white text-zinc-900 font-light focus:border-zinc-900 focus:outline-none resize-none"
        />
      </div>
      <div className="flex gap-3 pt-4">
        <button
          type="button"
          onClick={onCancel}
          className="flex-1 px-4 py-3 border border-zinc-200 rounded-lg text-zinc-600 hover:bg-zinc-50 transition-colors"
        >
          取消
        </button>
        <button
          type="submit"
          className="flex-1 px-4 py-3 bg-zinc-900 text-white rounded-lg hover:bg-zinc-800 transition-colors"
        >
          保存
        </button>
      </div>
    </form>
  )
}
