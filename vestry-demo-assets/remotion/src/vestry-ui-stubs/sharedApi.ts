export const useListCategoriesCategoriesGet = () => ({
  data: {
    items: [
      { id: 'cat_1', name: 'Visa', type: 'expense', full_path: 'Travel / Visa', is_leaf: true },
      { id: 'cat_income', name: 'Salary', type: 'income', full_path: 'Income / Salary', is_leaf: true },
      { id: 'cat_expense', name: 'Dining', type: 'expense', full_path: 'Dining', is_leaf: true },
      { id: 'cat_app', name: 'Apps', type: 'expense', full_path: 'Subscriptions / Apps', is_leaf: true },
      { id: 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff', name: '学习', type: 'expense', full_path: '购物 / 学习', is_leaf: true },
    ],
  },
});

export const useListAccountsAccountsGet = () => ({
  data: {
    data: [
      {
        id: 'acct_1',
        name: 'HSBC Premier',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 420000,
        last_activity_date: '2026-06-03',
      },
      {
        id: 'acct_income',
        name: 'Brokerage Cash',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 180000,
        last_activity_date: '2026-06-03',
      },
      {
        id: 'acct_expense',
        name: 'Amex Platinum',
        type: 'liability',
        currency_code: 'HKD',
        current_balance: -12500,
        last_activity_date: '2026-06-02',
      },
    ],
  },
});
