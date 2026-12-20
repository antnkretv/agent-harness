# merge

PR правки вливает человек, а при вызове `/ah-release-version --merge agent` - агент после проверок PR, способом из таблицы
`mergeMethods`; в обход защиты ветки не вливай. Release PR остается открытым до мержа правки
([`.harness/kit/process.md` §11](../../../process.md#11-релиз-и-хотфикс)).
