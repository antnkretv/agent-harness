# TypeScript

| Критерий | Конструкции |
| --- | --- |
| 2. Размытые состояния | Признак: несколько полей `x?: T` или `T \| null`, которые заполнены только вместе, или флаги `isX` и `status` рядом с полями, которые значимы только при одном значении. Объединение: union объектных типов с полем-литералом `kind: "..."`; разбор - `switch` по `kind` с веткой `default: return assertNever(value)`, где `function assertNever(x: never): never` бросает исключение. Нужен `strictNullChecks` (входит в `strict: true`) |
| 3. Границы | Типы стираются при компиляции и ничего не проверяют: проверка на входе - схема (Zod, Valibot, JSON Schema через Ajv), тип выводится из схемы: `z.infer` у Zod, `v.InferOutput` у Valibot, `FromSchema` из json-schema-to-ts для JSON Schema. DTO и типы сгенерированных клиентов API не выходят за слой границы. Внутри - `readonly` поля, `readonly T[]`, `as const` (действуют только при компиляции и только на верхнем уровне), идентификаторы - branded types (`string & { readonly __brand: "OrderId" }`) вместо голых `string` |
| 4. Циклы | Признак: цикл между модулями, `import type` ради обхода цикла, файлы-бочки `index.ts`, которые реэкспортируют все и замыкают импорты. Базовые примитивы - в нижний модуль `types.ts` без импортов из проекта. Найти циклы помогает `madge --circular --extensions ts,tsx src` или правило `import/no-cycle` из `eslint-plugin-import` |
| 5. Узкие интерфейсы | Узкий `interface` или `Pick<T, ...>` под нужды потребителя вместо целого объекта. Не передавать store, контекст React и конфиг целиком |
