export const useAccountsForType = () => ({
  data: {
    source_accounts: [
      { id: 'acct_1', name: 'HSBC Premier', type: 'checking', currency_code: 'HKD', current_balance: 420000 },
      { id: 'acct_income', name: 'Brokerage Cash', type: 'cash', currency_code: 'HKD', current_balance: 180000 },
      { id: 'acct_expense', name: 'Amex Platinum', type: 'credit', currency_code: 'HKD', current_balance: -12500 },
      { id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee', name: '花呗 (CNY)', type: 'credit', currency_code: 'CNY', current_balance: -3068.06 },
    ],
    destination_accounts: [
      { id: 'acct_1', name: 'HSBC Premier', type: 'checking', currency_code: 'HKD', current_balance: 420000 },
      { id: 'acct_income', name: 'Brokerage Cash', type: 'cash', currency_code: 'HKD', current_balance: 180000 },
    ],
  },
});
