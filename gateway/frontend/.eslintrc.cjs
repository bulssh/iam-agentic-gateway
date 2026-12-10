module.exports = {
  root: true,
  env: { browser: true, es2020: true },
  ignorePatterns: ['dist', '.eslintrc.cjs'],
  parser: '@typescript-eslint/parser',
  extends: [
    'eslint:recommended',
    'plugin:@typescript-eslint/eslint-recommended',
    'plugin:react-hooks/recommended',
  ],
  rules: {
    // TypeScript controle deja les variables inutilisees, y compris dans le JSX.
    'no-unused-vars': 'off',
  },
  overrides: [
    {
      files: ['*.config.js', '*.config.ts'],
      env: { node: true },
    },
  ],
}
