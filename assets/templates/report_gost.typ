// R&D Workbench — Отчёт о НИОКР по ГОСТ 7.32-2017 и Карта тех. уровня по ГОСТ 2.116-84 (РК)
// Данные поступают строго через data.json (100% защита от ошибок разметки).

#let data = json("data.json")

#set page(
  paper: "a4",
  flipped: data.page.landscape,
  margin: (top: 18mm, bottom: 18mm, left: 20mm, right: 14mm),
  header: context {
    if counter(page).get().first() > 1 [
      #set text(size: 7.5pt, fill: rgb("#475569"))
      #grid(
        columns: (1fr, auto),
        align: (left, right),
        [#data.study.topic_code · #data.study.title],
        [ГОСТ 7.32-2017 / ГОСТ 2.116-84],
      )
      #v(-2pt)
      #line(length: 100%, stroke: 0.4pt + rgb("#94a3b8"))
    ]
  },
  footer: context {
    if counter(page).get().first() > 1 [
      #line(length: 100%, stroke: 0.4pt + rgb("#94a3b8"))
      #v(2pt)
      #set text(size: 7.5pt, fill: rgb("#475569"))
      #grid(
        columns: (1fr, auto),
        align: (left, right),
        [#data.study.org_name · Валюта расчётов: #data.study.currency (параллельно \$ и ₸ по курсу #data.study.exchange_rate_kzt ₸/\$)],
        [Лист #counter(page).display("1 из 1", both: true)],
      )
    ]
  },
)

#set text(
  font: "DejaVu Sans",
  lang: "ru",
  size: data.page.base_font_pt * 1pt,
  fill: rgb("#0f172a"),
)

#set par(justify: false, leading: 0.58em)
#show heading: set block(sticky: true, above: 12pt, below: 5pt)

#let th-cell(body, align-mode: left) = table.cell(
  fill: rgb("#1e293b"),
  align: align-mode + horizon,
  inset: (x: 4.5pt, y: 4pt),
)[#text(fill: white, weight: "bold", size: data.page.table_font_pt * 1pt)[#body]]

#let td-cell(body, status: "normal", align-mode: left, bold: false) = {
  let bg = if status == "violation" {
    rgb("#fee2e2")
  } else if status == "warning" {
    rgb("#fef3c7")
  } else if status == "ok" {
    rgb("#dcfce7")
  } else if status == "kpi" {
    rgb("#f0fdfa")
  } else if status == "section" {
    rgb("#e2e8f0")
  } else if status == "formula" {
    rgb("#f8fafc")
  } else {
    white
  }

  let fg = if status == "violation" {
    rgb("#991b1b")
  } else if status == "warning" {
    rgb("#92400e")
  } else if status == "ok" {
    rgb("#166534")
  } else if status == "kpi" {
    rgb("#0f766e")
  } else {
    rgb("#0f172a")
  }

  let w = if bold or status == "violation" or status == "kpi" or status == "section" {
    "bold"
  } else {
    "regular"
  }

  table.cell(
    fill: bg,
    align: align-mode + horizon,
    inset: (x: 4.5pt, y: 3.5pt),
  )[#text(fill: fg, weight: w, size: data.page.table_font_pt * 1pt)[#body]]
}

// ==================== ТИТУЛЬНЫЙ ЛИСТ ПО ГОСТ 7.32-2017 (ДЛЯ ПОЛНОГО ОТЧЁТА) ====================
#if data.scope == "full" [
  #align(center)[
    #text(size: 10.5pt, weight: "bold")[#upper(data.study.org_name)]
  ]
  #v(10mm)

  #grid(
    columns: (1fr, 1fr),
    gutter: 12mm,
    align(left)[
      #text(size: 9pt)[
        Индекс: *#data.study.udk_code* \
        Шифр темы: *#data.study.topic_code* \
        Финансирование: *#data.study.funding_label*
      ]
    ],
    align(left)[
      #block(inset: (left: 12mm))[
        #text(size: 9.5pt, weight: "bold")[УТВЕРЖДАЮ] \
        #v(2mm)
        #text(size: 9pt)[#data.study.approver_info] \
        #v(3mm)
        #text(size: 9pt)[«\_\_\_» \_\_\_\_\_\_\_\_\_\_\_\_\_ #data.current_year г.]
      ]
    ],
  )

  #v(18mm)
  #align(center)[
    #text(size: 13pt, weight: "bold")[ОТЧЁТ] \
    #v(2mm)
    #text(size: 11pt, weight: "bold")[О НАУЧНО-ИССЛЕДОВАТЕЛЬСКОЙ И ОПЫТНО-КОНСТРУКТОРСКОЙ РАБОТЕ] \
    #v(2mm)
    #text(size: 9.5pt, fill: rgb("#334155"))[(КАРТА ТЕХНИЧЕСКОГО УРОВНЯ ПО ГОСТ 2.116-84 И ТЕХНИКО-ЭКОНОМИЧЕСКОЕ ОБОСНОВАНИЕ)] \
    #v(7mm)
    #text(size: 10pt)[по теме:] \
    #v(2mm)
    #block(
      width: 90%,
      fill: rgb("#f8fafc"),
      stroke: 0.7pt + rgb("#94a3b8"),
      radius: 3pt,
      inset: 9pt,
    )[
      #text(size: 12pt, weight: "bold")[#data.study.title]
    ]
  ]

  #v(1fr)
  #grid(
    columns: (1fr, auto),
    align: (left, right),
    [
      #text(size: 9pt)[
        Руководитель / исполнитель НИОКР: \
        *#data.study.author*
      ]
    ],
    [
      #text(size: 9pt)[
        Дата формирования: *#data.generated_at* \
        Налоговый режим ТЭО: *#data.gost.tax_summary*
      ]
    ],
  )
  #v(8mm)
  #align(center)[
    #text(size: 9.5pt, weight: "bold")[Республика Казахстан · #data.current_year]
  ]
  #pagebreak()

  // ==================== РЕФЕРАТ И НОРМАТИВНЫЕ ССЫЛКИ ПО ГОСТ 7.32-2017 ====================
  == РЕФЕРАТ

  #text(size: 8.8pt)[
    Отчёт содержит результаты многокритериального квалиметрического анализа вариантов исполнения и расчёта экономической эффективности внедрения НИОКР: рассмотрено вариантов — *#data.summary.total_variants* (допущено по ТЗ — *#data.summary.passed_count*, в буферной зоне допусков — *#data.summary.warning_count*, отклонено по обязательным ограничениям ТЗ — *#data.summary.rejected_count*), контролируемых характеристик — *#data.gost.columns_count*. Базовая валюта расчёта — *#data.study.currency* (с бивалютным пересчётом в \$ и ₸ по курсу *#data.study.exchange_rate_kzt ₸/\$*), горизонт оценки — *#data.study.horizon_years лет*, норматив дисконтирования $E_н$ — *#data.study.discount_rate_pct%*.
  ]
  #v(3pt)
  #text(size: 8.2pt, weight: "bold", fill: rgb("#1e293b"))[
    КЛЮЧЕВЫЕ СЛОВА: НИОКР, ТЕХНИЧЕСКОЕ ЗАДАНИЕ, УРОВЕНЬ ГОТОВНОСТИ ТЕХНОЛОГИЙ (УГТ), КАРТА ТЕХНИЧЕСКОГО УРОВНЯ, КВАЛИМЕТРИЯ, БАЗОВЫЙ ОБРАЗЕЦ, ПРИВЕДЁННЫЕ ЗАТРАТЫ, ЧИСТЫЙ ДИСКОНТИРОВАННЫЙ ДОХОД (ЧДД), ВНУТРИСТРАНОВАЯ ЦЕННОСТЬ (ВЦ).
  ]
  #v(3pt)
  #text(size: 8.8pt)[
    *Объект и цель работы (по ТЗ):* #data.study.goal \
    *Эталон сравнения (базовый образец по ГОСТ 2.116-84):* #data.gost.baseline_name. \
    *Краткий вывод:* #data.gost.leader_summary
  ]

  == НОРМАТИВНЫЕ ССЫЛКИ И СОКРАЩЕНИЯ

  #text(size: 8.2pt)[
    1. *ГОСТ 15.101-98* Система разработки и постановки продукции на производство. Порядок выполнения научно-исследовательских работ. \
    2. *ГОСТ 7.32-2017* Отчёт о научно-исследовательской работе. Структура и правила оформления (действует в РК). \
    3. *ГОСТ 2.116-84* ЕСКД. Карта технического уровня и качества продукции (квалиметрическое сопоставление с базовым образцом). \
    4. *Методика определения уровней готовности технологий (УГТ 1–9)* Министерства науки и высшего образования Республики Казахстан. \
    5. *Налоговый кодекс Республики Казахстан* (учёт КПН, НДС и налоговых вычетов/преференций по расходам на НИОКР). \
    *Сокращения:* *УГТ* — уровень готовности технологий; *К_ту* — комплексный показатель технического уровня; *I_кач* — интегральный показатель качества; *КВ* — капитальные вложения; *З_пр* — приведённые годовые затраты; *ЧДД* — чистый дисконтированный доход; *ВНД* — внутренняя норма доходности; *ИД* — индекс доходности; *ВЦ* — доля внутристрановой ценности (местное содержание РК).
  ]

  // ==================== РАЗДЕЛ 1. ТРЕБОВАНИЯ ТЗ ====================
  == 1. Исходные технические требования ТЗ и коэффициенты весомости

  #if data.weight_warning != "" [
    #block(
      width: 100%,
      fill: rgb("#fef3c7"),
      stroke: 0.6pt + rgb("#f59e0b"),
      radius: 2pt,
      inset: 5pt,
    )[#text(size: 8pt, fill: rgb("#92400e"))[*Примечание:* #data.weight_warning]]
  ]

  #table(
    columns: (auto, 1.5fr, auto, auto, 1.2fr, auto, auto, auto, auto),
    stroke: 0.4pt + rgb("#cbd5e1"),
    table.header(
      th-cell([Код]),
      th-cell([Показатель качества]),
      th-cell([Тип], align-mode: center),
      th-cell([Ед.], align-mode: center),
      th-cell([Расчётная формула]),
      th-cell([Норма по ТЗ], align-mode: center),
      th-cell([Допуск], align-mode: right),
      th-cell([Критерий], align-mode: center),
      th-cell([Вес m_i], align-mode: right),
      repeat: true,
    ),
    ..for c in data.criteria_rows {
      (
        td-cell(c.key),
        td-cell(c.label, bold: c.is_scoring),
        td-cell(c.data_type, align-mode: center),
        td-cell(c.unit, align-mode: center),
        td-cell(c.formula, status: if c.data_type == "formula" { "formula" } else { "normal" }),
        td-cell(c.limit_str, align-mode: center),
        td-cell(c.buffer_str, align-mode: right),
        td-cell(c.direction_str, align-mode: center),
        td-cell(c.weight_str, align-mode: right, bold: c.is_scoring),
      )
    }
  )

  // ==================== РАЗДЕЛ 2. КАРТА ТЕХНИЧЕСКОГО УРОВНЯ (ГОСТ 2.116-84) ====================
  == 2. Карта технического уровня и качества продукции (ГОСТ 2.116-84)

  #text(size: 8.2pt, fill: rgb("#334155"))[
    Базовый образец (эталон сравнения): *#data.gost.baseline_name*. Относительные показатели $q_i = P_i / P_"баз"$ (при «Больше — лучше») или $q_i = P_"баз" / P_i$ (при «Меньше — лучше»). При $K_"ту" > 1.00$ изделие превосходит базовый образец.
  ]
  #v(3pt)

  #if data.trade_study.rows.len() == 0 [
    #text(style: "italic", fill: rgb("#64748b"))[Нет вариантов, удовлетворяющих обязательным ограничениям ТЗ.]
  ] else [
    #for block_tbl in data.trade_study.chunks [
      #if data.trade_study.chunks.len() > 1 [
        #text(size: 8pt, weight: "bold", fill: rgb("#475569"))[#block_tbl.subtitle]
        #v(2pt)
      ]
      #table(
        columns: block_tbl.col_widths.map(w => if w == "flex" { 1.4fr } else { auto }),
        stroke: 0.4pt + rgb("#cbd5e1"),
        table.header(
          ..block_tbl.headers.map(h => th-cell(h.title, align-mode: if h.align == "right" { right } else if h.align == "center" { center } else { left })),
          repeat: true,
        ),
        ..for row in block_tbl.rows {
          row.map(cell => td-cell(
            cell.text,
            status: cell.status,
            align-mode: if cell.align == "right" { right } else if cell.align == "center" { center } else { left },
            bold: cell.bold,
          ))
        }
      )
      #v(4pt)
    ]
  ]

  // ==================== РАЗДЕЛ 3. СМЕТА НИОКР И ТЭО РК ====================
  == 3. Смета затрат на НИОКР и расчёт экономической эффективности внедрения (РК)

  #if data.teo.has_finalists [
    #table(
      columns: (1.9fr, ..data.teo.finalist_headers.map(_ => 1fr)),
      stroke: 0.4pt + rgb("#cbd5e1"),
      table.header(
        th-cell([Статья затрат / Показатель эффективности (#data.study.currency; итоги в \$ и ₸ по #data.study.exchange_rate_kzt ₸/\$)]),
        ..data.teo.finalist_headers.map(fh => th-cell(fh, align-mode: right)),
        repeat: true,
      ),
      ..for r in data.teo.rows {
        (
          td-cell(r.label, status: r.row_status, bold: r.bold),
          ..r.values.map(v => td-cell(v.text, status: v.status, align-mode: right, bold: r.bold)),
        )
      }
    )
  ] else [
    #text(style: "italic", fill: rgb("#64748b"))[Финалисты для расчёта ТЭО отсутствуют.]
  ]

  // ==================== РАЗДЕЛ 4. ВЕДОМОСТЬ РИСКОВ ====================
  == 4. Ведомость технических и производственных рисков ОКР

  #if data.risks.len() == 0 [
    #text(style: "italic", fill: rgb("#64748b"))[Риски не зарегистрированы.]
  ] else [
    #table(
      columns: (1.1fr, 1.6fr, auto, auto, auto, 1.8fr),
      stroke: 0.4pt + rgb("#cbd5e1"),
      table.header(
        th-cell([Вариант исполнения]),
        th-cell([Наименование и фактор риска]),
        th-cell([P (1–5)], align-mode: center),
        th-cell([I (1–5)], align-mode: center),
        th-cell([Индекс P×I], align-mode: center),
        th-cell([Организационно-технические меры снижения]),
        repeat: true,
      ),
      ..for rk in data.risks {
        (
          td-cell(rk.variant_name, bold: true),
          td-cell(rk.description),
          td-cell(rk.probability, align-mode: center),
          td-cell(rk.impact, align-mode: center),
          td-cell(rk.risk_index, status: rk.status, align-mode: center, bold: true),
          td-cell(rk.mitigation),
        )
      }
    )
  ]
]

// ==================== ВЕДОМОСТЬ ВАРИАНТОВ (ПРИЛОЖЕНИЕ А ИЛИ ВЫГРУЗКА ТАБЛИЦЫ) ====================
#if data.scope == "full" [
  == ПРИЛОЖЕНИЕ А. Сводная ведомость рассмотренных вариантов исполнения
] else [
  #block(
    width: 100%,
    fill: rgb("#f8fafc"),
    stroke: 0.7pt + rgb("#94a3b8"),
    radius: 3pt,
    inset: 8pt,
  )[
    #text(size: 8pt, weight: "bold", fill: rgb("#0f766e"))[#data.study.org_name · #data.study.topic_code] \
    #text(size: 12pt, weight: "bold")[ВЕДОМОСТЬ СРАВНЕНИЯ ВАРИАНТОВ: #data.study.title]
  ]
  #v(4pt)
]

#if data.variants_chunks.len() == 0 [
  #text(style: "italic", fill: rgb("#64748b"))[Ведомость вариантов пуста.]
] else [
  #for chunk in data.variants_chunks [
    #if data.variants_chunks.len() > 1 [
      #text(size: 8pt, weight: "bold", fill: rgb("#475569"))[#chunk.subtitle]
      #v(2pt)
    ]
    #table(
      columns: chunk.col_widths.map(w => if w == "flex" { 1.3fr } else if w == "wide" { 1.7fr } else { auto }),
      stroke: 0.4pt + rgb("#cbd5e1"),
      table.header(
        ..chunk.headers.map(h => th-cell(h.title, align-mode: if h.align == "right" { right } else if h.align == "center" { center } else { left })),
        repeat: true,
      ),
      ..for row in chunk.rows {
        row.map(cell => {
          if cell.url != "" {
            table.cell(
              fill: white,
              align: left + horizon,
              inset: (x: 4.5pt, y: 3.5pt),
            )[#link(cell.url)[#text(fill: rgb("#1d4ed8"), size: data.page.table_font_pt * 1pt)[#cell.text]]]
          } else {
            td-cell(
              cell.text,
              status: cell.status,
              align-mode: if cell.align == "right" { right } else if cell.align == "center" { center } else { left },
              bold: cell.bold,
            )
          }
        })
      }
    )
    #v(5pt)
  ]
]

#if data.scope == "full" [
  == ПРИЛОЖЕНИЕ Б. Протокол отсева вариантов по обязательным требованиям ТЗ

  #if data.rejected.len() == 0 [
    #text(style: "italic", fill: rgb("#166534"))[Отклонённых вариантов нет — все рассмотренные образцы удовлетворяют ТЗ.]
  ] else [
    #table(
      columns: (auto, 1.2fr, 0.9fr, auto, 2.2fr),
      stroke: 0.4pt + rgb("#cbd5e1"),
      table.header(
        th-cell([№], align-mode: center),
        th-cell([Наименование образца]),
        th-cell([Изготовитель / Разработчик]),
        th-cell([УГТ], align-mode: center),
        th-cell([Заключение о несоответствии пунктам ТЗ]),
        repeat: true,
      ),
      ..for rj in data.rejected {
        (
          td-cell(rj.idx, align-mode: center),
          td-cell(rj.name, bold: true),
          td-cell(rj.vendor),
          td-cell(rj.trl, align-mode: center),
          td-cell(rj.reasons, status: "violation"),
        )
      }
    )
  ]
]
