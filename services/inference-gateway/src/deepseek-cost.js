import card from '../../../vestry/infrastructure/deepseek_tariffs.json' with { type: 'json' }

// Select the shared tariff; AI Gateway owns usage extraction and cost arithmetic.
// Its custom-provider cost path currently treats cache reads as ADDITIONAL to
// input_tokens, while DeepSeek Responses includes them in input_tokens already.
// Supply the cache discount as a credit: input*I + cached*(C-I) + output*O.
// Live evidence: artifacts/inference-user-insights-20261031/. Do not apply this
// adjustment to Cloudflare's native OpenAI/DeepSeek provider implementations.
export function deepSeekGatewayCost(model, now = new Date()) {
  const timestamp = now.toISOString()
  const tariff = card.tariffs.find((entry) =>
    entry.models.includes(model) && now.getTime() >= Date.parse(entry.start) &&
    (!entry.end || now.getTime() < Date.parse(entry.end))
  )
  if (!tariff) return null
  const day = timestamp.slice(0, 10)
  const peak = now.getUTCDay() >= 1 && now.getUTCDay() <= 5 &&
    card.peak_utc_windows.some(([start, end]) => now.getUTCHours() >= start && now.getUTCHours() < end) &&
    !card.holidays.some(([start, end]) => day >= start && day <= end)
  const [input, cached, output] = peak && tariff.peak ? tariff.peak : tariff.off_peak
  return {
    version: `deepseek-${tariff.served_model}-${tariff.start}`,
    rates: {
      per_token_in: Number(input) / 1_000_000,
      per_cache_read_token: (Number(cached) - Number(input)) / 1_000_000,
      per_token_out: Number(output) / 1_000_000,
    },
  }
}
