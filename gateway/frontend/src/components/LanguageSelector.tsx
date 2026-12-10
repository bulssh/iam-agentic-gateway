import * as Menu from '@radix-ui/react-dropdown-menu'
import { useTranslation } from 'react-i18next'
import { Globe, ChevronDown } from 'lucide-react'
import { languages } from '../i18n'

export default function LanguageSelector() {
  const { i18n, t } = useTranslation()
  const currentLang = languages.find((language) => language.code === i18n.resolvedLanguage) || languages[0]

  return (
    <Menu.Root>
      <Menu.Trigger asChild>
        <button
          type="button"
          aria-label={t('accessibility.language', { language: currentLang.name })}
          className="flex items-center px-3 py-2 text-gray-700 bg-gray-100 rounded-lg hover:bg-gray-200 transition-colors"
        >
          <Globe aria-hidden="true" className="w-4 h-4 mr-2" />
          <span aria-hidden="true" className="mr-1">{currentLang.flag}</span>
          <span className="hidden sm:inline">{currentLang.name}</span>
          <ChevronDown aria-hidden="true" className="w-4 h-4 ml-1" />
        </button>
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Content align="end" sideOffset={8} className="w-48 bg-white rounded-lg shadow-lg border border-gray-200 py-1 z-50">
          <Menu.RadioGroup value={currentLang.code} onValueChange={(language) => { void i18n.changeLanguage(language) }}>
            {languages.map((language) => (
              <Menu.RadioItem
                key={language.code}
                value={language.code}
                lang={language.code}
                className="w-full px-4 py-2 text-left flex items-center text-gray-800 data-[highlighted]:bg-blue-100"
              >
                <span aria-hidden="true" className="text-xl mr-3">{language.flag}</span>
                {language.name}
                <Menu.ItemIndicator className="ml-auto text-blue-700" aria-hidden="true">✓</Menu.ItemIndicator>
              </Menu.RadioItem>
            ))}
          </Menu.RadioGroup>
        </Menu.Content>
      </Menu.Portal>
    </Menu.Root>
  )
}
