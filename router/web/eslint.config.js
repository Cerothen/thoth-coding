// eslint.config.js
import i18next from 'eslint-plugin-i18next';
import tseslint from 'typescript-eslint';

export default tseslint.config(
  { ignores: ['dist'] },
  ...tseslint.configs.recommended,
  {
    // Text in the code instead of the catalogues is an error.
    files: ['src/**/*.tsx'],
    ...i18next.configs['flat/recommended'],
    rules: { 'i18next/no-literal-string': ['error', { mode: 'jsx-text-only', 'jsx-attributes': { include: ['title', 'aria-label', 'placeholder', 'label', 'legend', 'description'] } }] },
  },
  {
    // Pages are put together from src/kit. What the kit wraps isn't used directly.
    files: ['src/pages/**/*.tsx'],
    rules: {
      'max-lines': ['error', { max: 250, skipBlankLines: true, skipComments: true }],
      'no-restricted-syntax': ['error', { selector: 'Literal[value=/^#[0-9a-f]{3,8}$/i]', message: 'Use a color of the theme, see docs/ui/03-colour.md.' }],
      'no-restricted-imports': ['error', {
        paths: [
          { name: '@mantine/core', importNames: ['Modal', 'Drawer', 'Table', 'MultiSelect', 'TagsInput'], message: 'Use the kit, see docs/ui/components.md.' },
          { name: 'mantine-datatable', message: 'Use DataTable or ItemList of the kit.' },
        ],
        patterns: [{ group: ['@dnd-kit/*'], message: 'Use LinkList of the kit.' }],
      }],
    },
  },
);
