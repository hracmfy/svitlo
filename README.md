# Відключення світла по областях України

Сайт: https://hracmfy.github.io/svitlo/

Оцінка годин без світла в кожній області з відкритих джерел: дописи НЕК «Укренерго» та обленерго в Telegram,
реальні графіки обленерго (архів [wattlo-data](https://github.com/termit-uanic/wattlo-data)), датчики Світлобота, IODA.
Як рахується — вкладка «Методика» на сайті.

Дані оновлюються автоматично кожні 3 години (`.github/workflows/update.yml`): код у `pipeline/code`, шаблон сторінки —
`pipeline/page.html`, архів дописів — `pipeline/raw`, готові дані — `data/`. Запустити вручну: вкладка Actions →
«Оновлення даних» → Run workflow.
