export const installmentKeys = {
  all: ['installments'] as const,
  list: (activeOnly?: boolean) => [...installmentKeys.all, 'list', activeOnly] as const,
}
