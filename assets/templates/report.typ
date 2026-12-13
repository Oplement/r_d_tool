// R&D Workbench — Инженерный отчёт (Typst Template)
// Все пользовательские данные поступают строго через JSON без интерполяции кода.

#let data = json("data.json")

#set page(
  paper: "a4",
  flipped: data.page.landscape,
  margin: (top: 16mm, bottom: 16mm, left: 14mm, right: 14mm),
  header: context {
    if counter(page).get().first() > 1 [
      #set text(size: 7.5pt, fill: rgb("#64748b"))
      #grid(
        columns: (1fr, auto),
        align: (left, right),
        [#data.study.title],
        [R&D Workbench · #data.generated_at],
      )
      #v(-2pt)
      #line(length: 100%, stroke: 0.4pt + rgb("#cbd5e1"))
    ]
  },
  footer: context [
    #line(length: 100%, stroke: 0.4pt + rgb("#cbd5e1"))
    #v(2pt)
    #set text(size: 7.5pt, fill: rgb("#64748b"))
    #grid(
      columns: (1fr, auto),
      align: (left, right),
      [Автор: #data.study.author · Валюта: #data.study.currency],
      [Стр. #counter(page).display("1 / 1", both: true)],
    )
  ],
)

#set text(
  font: "DejaVu Sans",
  lang: "ru",
  size: data.page.base_font_pt * 1pt,
  fill: rgb("#0f172a"),
)

#set par(justify: false, leading: 0.55em)
#show heading: set block(sticky: true, above: 11pt, below: 5pt)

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
    rgb("#eff6ff")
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
    rgb("#1e3a8a")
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

// ==================== ТИТУЛЬНЫЙ БЛОК ====================
#block(
  width: 100%,
  fill: rgb("#f8fafc"),
  stroke: 0.8pt + rgb("#94a3b8"),
  radius: 3pt,
  inset: 10pt,
)[
  #grid(
    columns: (1fr, auto),
    gutter: 10pt,
    [
      #text(size: 8pt, weight: "bold", fill: rgb("#1d4ed8"))[#data.report_subtitle]
      #v(2pt)
      #text(size: 14pt, weight: "bold", fill: rgb("#0f172a"))[#data.study.title]
    ],
    align(right)[
      #text(size: 8pt, fill: rgb("#475569"))[
        Дата выгрузки: *#data.generated_at* \
        Автор: *#data.study.author* \
        Валюта: *#data.study.currency* · Горизонт: *#data.study.horizon_years л.* · Ставка r: *#data.study.discount_rate_pct%*
      ]
    ],
  )
  #v(5pt)
  #line(length: 100%, stroke: 0.5pt + rgb("#cbd5e1"))
  #v(4pt)
  #text(size: 8.5pt)[*Цель и граничные условия:* #data.study.goal]
  #v(4pt)
  #grid(
    columns: (1fr, 1fr, 1fr, 1fr),
    gutter: 6pt,
    block(fill: white, stroke: 0.5pt + rgb("#cbd5e1"), radius: 2pt, inset: 5pt, width: 100%)[
      #text(size: 7.5pt, fill: rgb("#64748b"))[Всего вариантов] \
      #text(size: 10pt, weight: "bold")[#data.summary.total_variants]
    ],
    block(fill: rgb("#dcfce7"), stroke: 0.5pt + rgb("#86efac"), radius: 2pt, inset: 5pt, width: 100%)[
      #text(size: 7.5pt, fill: rgb("#166534"))[Прошли отсев] \
      #text(size: 10pt, weight: "bold", fill: rgb("#166534"))[#data.summary.passed_count]
    ],
    block(fill: rgb("#fef3c7"), stroke: 0.5pt + rgb("#fcd34d"), radius: 2pt, inset: 5pt, width: 100%)[
      #text(size: 7.5pt, fill: rgb("#92400e"))[В буферной зоне] \
      #text(size: 10pt, weight: "bold", fill: rgb("#92400e"))[#data.summary.warning_count]
    ],
    block(fill: rgb("#fee2e2"), stroke: 0.5pt + rgb("#fca5a5"), radius: 2pt, inset: 5pt, width: 100%)[
      #text(size: 7.5pt, fill: rgb("#991b1b"))[Отсеяно (Deal-breakers)] \
      #text(size: 10pt, weight: "bold", fill: rgb("#991b1b"))[#data.summary.rejected_count]
    ],
  )
]

// ==================== ПОЛНЫЙ ПАКЕТ: ПАСПОРТ, TRADE STUDY, ТЭО, РИСКИ ====================
#if data.scope == "full" [
  == 1. Схема характеристик, жёстких отсекателей и критериев оценки

  #if data.weight_warning != "" [
    #block(
      width: 100%,
      fill: rgb("#fef3c7"),
      stroke: 0.6pt + rgb("#f59e0b"),
      radius: 2pt,
      inset: 6pt,
    )[#text(size: 8pt, fill: rgb("#92400e"))[*Примечание по весам:* #data.weight_warning]]
  ]

  #table(
    columns: (auto, 1.5fr, auto, auto, 1.2fr, auto, auto, auto, auto),
    stroke: 0.4pt + rgb("#cbd5e1"),
    table.header(
      th-cell([Ключ]),
      th-cell([Характеристика]),
      th-cell([Тип], align-mode: center),
      th-cell([Ед.], align-mode: center),
      th-cell([Формула]),
      th-cell([Отсекатель], align-mode: center),
      th-cell([Буфер], align-mode: right),
      th-cell([Оптимизация], align-mode: center),
      th-cell([Вес %], align-mode: right),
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

  == 2. Итоговый рейтинг кандидатов (Матрица релевантности / Trade Study)

  #if data.trade_study.rows.len() == 0 [
    #text(style: "italic", fill: rgb("#64748b"))[Нет кандидатов, прошедших все жёсткие отсекатели.]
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

  == 3. Сравнительное технико-экономическое обоснование (ТЭО финалистов)

  #if data.teo.has_finalists [
    #table(
      columns: (1.8fr, ..data.teo.finalist_headers.map(_ => 1fr)),
      stroke: 0.4pt + rgb("#cbd5e1"),
      table.header(
        th-cell([Статья затрат / Показатель (#data.study.currency)]),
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
    #text(style: "italic", fill: rgb("#64748b"))[Нет финалистов для расчёта ТЭО.]
  ]

  == 4. Матрица технических и проектных рисков

  #if data.risks.len() == 0 [
    #text(style: "italic", fill: rgb("#64748b"))[Риски для исследования не зарегистрированы.]
  ] else [
    #table(
      columns: (1.1fr, 1.6fr, auto, auto, auto, 1.8fr),
      stroke: 0.4pt + rgb("#cbd5e1"),
      table.header(
        th-cell([Вариант]),
        th-cell([Описание риска]),
        th-cell([P (1–5)], align-mode: center),
        th-cell([I (1–5)], align-mode: center),
        th-cell([Индекс P×I], align-mode: center),
        th-cell([Мера митигации]),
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

// ==================== БАЗА ВАРИАНТОВ (ОСНОВНАЯ ИЛИ ПРИЛОЖЕНИЕ) ====================
#if data.scope == "full" [
  == 5. Приложение А. Сводная база вариантов
] else [
  == Сводная база вариантов исполнения
]

#if data.variants_chunks.len() == 0 [
  #text(style: "italic", fill: rgb("#64748b"))[База вариантов пуста.]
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

// ==================== ОТСЕЯННЫЕ ВАРИАНТЫ (AUDIT TRAIL) ====================
#if data.scope == "full" [
  == 6. Приложение Б. Журнал отсеянных вариантов (Deal-breakers Audit Trail)

  #if data.rejected.len() == 0 [
    #text(style: "italic", fill: rgb("#166534"))[Отсеянных вариантов нет — все кандидаты соответствуют граничным условиям.]
  ] else [
    #table(
      columns: (auto, 1.2fr, 0.9fr, auto, 2.2fr),
      stroke: 0.4pt + rgb("#cbd5e1"),
      table.header(
        th-cell([№], align-mode: center),
        th-cell([Вариант]),
        th-cell([Производитель]),
        th-cell([TRL], align-mode: center),
        th-cell([Причины отсева (нарушенные ограничения)]),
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
