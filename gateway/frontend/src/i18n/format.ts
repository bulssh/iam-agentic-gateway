import i18n from './index'

const dateTime: Intl.DateTimeFormatOptions = { dateStyle: 'short', timeStyle: 'medium' }

export function formatLocalDate(
  value: string | null | undefined,
  options: Intl.DateTimeFormatOptions = dateTime,
) {
  return value ? new Date(value).toLocaleString(i18n.resolvedLanguage, options) : '-'
}

export function formatLocalNumber(value: number) {
  return value.toLocaleString(i18n.resolvedLanguage)
}
