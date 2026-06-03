const tags = ['固定支出', '日常开支', '意外支出', 'travel', 'family office'];

export const useTransactionBusinessTags = () => ({
  data: {
    tags: tags.map((tag, index) => ({ tag, count: 20 - index })),
    total_transactions_with_business_tag: 72,
  },
});

export const resolveBusinessTagOptions = (payload?: { tags?: Array<{ tag: string }> }) => {
  const apiTags = payload?.tags?.map((entry) => entry.tag).filter(Boolean) ?? [];
  return Array.from(new Set([...tags, ...apiTags]));
};
