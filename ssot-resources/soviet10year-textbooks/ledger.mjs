#!/usr/bin/env node
/**
 * 盘上的产物、book.json 的索引、生产库的行，三方对账。
 *
 * validate.py 查一册的形状，reconcile.py 查印刷目录有没有被漏抽，都只看盘上。
 * 可是一课要在产品里能点开，得三样同时成立：产物在盘上、索引认得它、库里有它的行。
 * 这三样谁都不比对谁，于是「这套书有多少课」有四个互不相同的数——实测 2026-12-06：
 * book.json 合计 513、validate.py 报 510、盘上 530 个目录、库里 500 行。两课的时候
 * 肉眼能看出来，一千课的时候不能。
 *
 * 只判定本系列的课：id 取自各册目录的卡片、盘上的目录名和索引，别的内容（english-*）
 * 不在账内。
 *
 * 从仓库根跑：
 *     node ssot-resources/soviet10year-textbooks/ledger.mjs
 *
 * 有漂移时退出码 1。
 */
import { readFileSync, readdirSync, existsSync, statSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
export const ARTIFACTS = path.join(HERE, 'artifacts')
export const TOCS = path.join(HERE, 'toc')

/** 目录里所有卡片：id → 它起于哪个印刷页。层级与 assemble.toc_headings 一致。 */
export function tocCards(toc) {
  const cards = new Map()
  const put = (card) => {
    if (typeof card?.id === 'string') cards.set(card.id, card.page ?? null)
  }
  for (const content of toc.contents || []) {
    if (content.kind !== 'chapter') put(content)
    for (const section of content.lessons || []) {
      put(section)
      for (const topic of section.topics || []) put(topic)
    }
  }
  return cards
}

export function tocCardIds(toc) {
  return new Set(tocCards(toc).keys())
}

/** 一册已经转写出文本的印刷页。没有 `blocks` 的只是备了料，不算。 */
export function transcribedPrintedPages(bookDir) {
  const dir = path.join(bookDir, 'pages')
  if (!existsSync(dir)) return new Set()
  const done = new Set()
  for (const name of readdirSync(dir)) {
    const file = path.join(dir, name, 'page.json')
    if (!existsSync(file)) continue
    try {
      const doc = JSON.parse(readFileSync(file, 'utf8'))
      const printed = doc?.meta?.printed_page
      if (Number.isInteger(printed) && doc.blocks?.length) done.add(printed)
    } catch { /* 读不动就当没转写，别让整册算不出账 */ }
  }
  return done
}

/**
 * 哪些课的正文页没抽全。
 *
 * 一课的正文页是「它起的那页，到下一张卡起的那页之前」。下一张卡起的那页是收口页，
 * 两课共用，缺它只影响收口判断，不影响正文，所以不算截断。
 *
 * 这一类漂移是整本抽取时代留下的：`assemble` 把当时凑巧转写了的那几页拼成一课，
 * 于是 `lesson.json` 看着齐全，正文却只有 1/5。实测 2026-12-06：已入库的 481 课里
 * 14 课如此，盘上没入库的 36 课里 25 课如此（`7a/alg7-c1-ex` 正文 25 页只抽了 1 页）。
 */
export function truncatedLessons(cards, names, done) {
  const starts = [...cards.values()].filter(Number.isInteger).sort((a, b) => a - b)
  const out = []
  for (const name of names) {
    const start = cards.get(name)
    if (!Number.isInteger(start)) continue
    const next = starts.find((page) => page > start)
    const body = next === undefined ? [start] : Array.from(
      { length: next - start }, (_, i) => start + i)
    const missing = body.filter((page) => !done.has(page))
    if (missing.length) out.push({ id: name, body: body.length, missing })
  }
  return out
}

/** 一册盘上的产物：目录名 → 它自己报的 card_id（没有就是 null）。 */
export function diskLessons(bookDir) {
  const dir = path.join(bookDir, 'lessons')
  if (!existsSync(dir)) return new Map()
  const out = new Map()
  for (const name of readdirSync(dir).sort()) {
    const lesson = path.join(dir, name)
    if (!statSync(lesson).isDirectory()) continue
    let cardId = null
    try {
      cardId = JSON.parse(readFileSync(path.join(lesson, 'lesson.json'), 'utf8')).card_id ?? null
    } catch { cardId = null }
    out.set(name, cardId)
  }
  return out
}

/** book.json 列出的课。 */
export function indexLessons(bookDir) {
  const file = path.join(bookDir, 'book.json')
  if (!existsSync(file)) return new Set()
  const doc = JSON.parse(readFileSync(file, 'utf8'))
  return new Set((doc.lessons || []).map((row) => row.card_id || row.id).filter(Boolean))
}

/**
 * 对一册算账。`dbIds` 是生产库里全部的行 id。
 *
 * 四类漂移，每一类都有它自己的后果，所以分开报而不是合成一个数：
 *   noAddress   产物没有 card_id——发布器按卡片 id 写行，没有地址就发不出去
 *   notIndexed  盘上有、索引没有——索引是别的工具的入口，它看不见这一课
 *   notOnDisk   索引有、盘上没有——索引指向不存在的产物
 *   notPublished / notOnDiskButInDb  盘与库的差
 */
export function auditBook(book, bookDir, dbIds, tocs = TOCS) {
  const disk = diskLessons(bookDir)
  const index = indexLessons(bookDir)
  const tocPath = path.join(tocs, book, 'zh.json')
  const tocDoc = existsSync(tocPath) ? JSON.parse(readFileSync(tocPath, 'utf8')) : null
  const cardPages = tocDoc ? tocCards(tocDoc) : new Map()
  const cards = new Set(cardPages.keys())
  const names = new Set(disk.keys())
  const mine = new Set([...names, ...index, ...cards])
  const published = [...dbIds].filter((id) => mine.has(id))
  const truncated = truncatedLessons(cardPages, names, transcribedPrintedPages(bookDir))
  return {
    book,
    cards: cards.size,
    truncated,
    truncatedPublished: truncated.filter((row) => dbIds.has(row.id)),
    disk: names.size,
    index: index.size,
    db: published.length,
    noAddress: [...disk].filter(([, cardId]) => !cardId).map(([name]) => name),
    notIndexed: [...names].filter((name) => !index.has(name)),
    notOnDisk: [...index].filter((id) => !names.has(id)),
    notPublished: [...names].filter((name) => !dbIds.has(name)),
    notOnDiskButInDb: published.filter((id) => !names.has(id)),
  }
}

export function auditAll(dbIds, artifacts = ARTIFACTS, tocs = TOCS) {
  return readdirSync(artifacts).sort()
    .filter((book) => statSync(path.join(artifacts, book)).isDirectory())
    .map((book) => auditBook(book, path.join(artifacts, book), dbIds, tocs))
}

export function drifted(rows) {
  return rows.filter((r) => r.noAddress.length || r.notIndexed.length
    || r.notOnDisk.length || r.notOnDiskButInDb.length || r.truncatedPublished.length)
}

const dbMark = (book, row) =>
  book.truncatedPublished.some((x) => x.id === row.id) ? '（已入库）' : ''

export function format(rows) {
  const lines = ['册      目录  盘上  索引  库里   漂移']
  const totals = { cards: 0, disk: 0, index: 0, db: 0 }
  for (const r of rows) {
    for (const k of Object.keys(totals)) totals[k] += r[k]
    const notes = []
    if (r.noAddress.length) notes.push(`${r.noAddress.length} 没地址`)
    if (r.notIndexed.length) notes.push(`${r.notIndexed.length} 不在索引`)
    if (r.notOnDisk.length) notes.push(`${r.notOnDisk.length} 索引指空`)
    if (r.notOnDiskButInDb.length) notes.push(`${r.notOnDiskButInDb.length} 库里有盘上无`)
    if (r.notPublished.length) notes.push(`${r.notPublished.length} 未入库`)
    if (r.truncated.length) {
      notes.push(`${r.truncated.length} 正文没抽全`
        + (r.truncatedPublished.length ? `（其中 ${r.truncatedPublished.length} 已入库）` : ''))
    }
    lines.push(`${r.book.padEnd(7)}${String(r.cards).padStart(4)}`
      + `${String(r.disk).padStart(6)}${String(r.index).padStart(6)}`
      + `${String(r.db).padStart(6)}   ${notes.join('、') || '—'}`)
  }
  lines.push(`${'合计'.padEnd(6)}${String(totals.cards).padStart(4)}`
    + `${String(totals.disk).padStart(6)}${String(totals.index).padStart(6)}`
    + `${String(totals.db).padStart(6)}`)
  for (const r of rows) {
    for (const [label, ids] of [
      ['没有地址（card_id 为空，发布器发不出去）', r.noAddress],
      ['盘上有、索引没有', r.notIndexed],
      ['索引有、盘上没有', r.notOnDisk],
      ['库里有、盘上没有', r.notOnDiskButInDb],
    ]) {
      if (ids.length) lines.push(`  ${r.book} ${label}: ${ids.join('、')}`)
    }
    for (const row of r.truncated) {
      lines.push(`  ${r.book} 正文没抽全${dbMark(r, row)}: ${row.id}`
        + ` —— 正文 ${row.body} 印刷页，缺 ${row.missing.length}`
        + `（${row.missing.slice(0, 6).join('、')}${row.missing.length > 6 ? '…' : ''}）`)
    }
  }
  return lines.join('\n')
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const { contentSql } = await import('../../.agents/skills/lib/content-db.mjs')
  const sql = contentSql()
  const dbIds = new Set((await sql`select id from "lemmadeck-schema".sr_lessons`).map((r) => r.id))
  await sql.end()
  const rows = auditAll(dbIds)
  console.log(format(rows))
  const bad = drifted(rows)
  if (bad.length) {
    console.log(`\n漂移: ${bad.length} 册 — ${bad.map((r) => r.book).join('、')}`)
    process.exit(1)
  }
  console.log('\nOK — 盘、索引、库三方一致')
}
