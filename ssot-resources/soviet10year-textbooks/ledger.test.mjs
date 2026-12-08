import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { auditBook as rawAuditBook, diskLessons, indexLessons, tocCardIds, tocCards,
  truncatedLessons, transcribedPrintedPages, drifted, format } from './ledger.mjs'

// 真目录不参与单元测试：给一个空的 toc 根，账目只由盘、索引、库三方决定。
const EMPTY_TOCS = mkdtempSync(path.join(tmpdir(), 'ledger-toc-'))
const auditBook = (book, dir, dbIds) => rawAuditBook(book, dir, dbIds, EMPTY_TOCS)

/** 搭一册：lessons/<名>/lesson.json + book.json。 */
function book({ disk = {}, index = [] }) {
  const dir = mkdtempSync(path.join(tmpdir(), 'ledger-'))
  for (const [name, cardId] of Object.entries(disk)) {
    mkdirSync(path.join(dir, 'lessons', name), { recursive: true })
    writeFileSync(path.join(dir, 'lessons', name, 'lesson.json'),
      JSON.stringify({ id: name, card_id: cardId }))
  }
  mkdirSync(dir, { recursive: true })
  writeFileSync(path.join(dir, 'book.json'),
    JSON.stringify({ lessons: index.map((id) => ({ card_id: id })) }))
  return dir
}

test('产物没有 card_id 就发不出去，单独报一类', () => {
  const dir = book({ disk: { 'phy8-c1-s1-n5': 'phy8-c1-s1-n5', 'x1-承上页': null },
                     index: ['phy8-c1-s1-n5', 'x1-承上页'] })
  const r = auditBook('8p', dir, new Set(['phy8-c1-s1-n5']))
  assert.deepEqual(r.noAddress, ['x1-承上页'])
})

test('盘上有、索引没有：索引看不见这一课', () => {
  const dir = book({ disk: { a: 'a', b: 'b' }, index: ['a'] })
  const r = auditBook('7a', dir, new Set(['a', 'b']))
  assert.deepEqual(r.notIndexed, ['b'])
  assert.deepEqual(r.notOnDisk, [])
})

test('索引有、盘上没有：索引指向不存在的产物', () => {
  const dir = book({ disk: { a: 'a' }, index: ['a', 'gone'] })
  const r = auditBook('7a', dir, new Set(['a']))
  assert.deepEqual(r.notOnDisk, ['gone'])
})

test('库里有、盘上没有：产品里有内容，源头没了', () => {
  // 库里那一行要先认定属于本系列才算账——它在目录、索引或盘上出现过才算。
  const stranger = auditBook('3m', book({ disk: { a: 'a' }, index: ['a'] }),
    new Set(['a', 'who-knows']))
  assert.deepEqual(stranger.notOnDiskButInDb, [])
  const mine = auditBook('3m', book({ disk: { a: 'a' }, index: ['a', 'math3-c3-s7'] }),
    new Set(['a', 'math3-c3-s7']))
  assert.deepEqual(mine.notOnDiskButInDb, ['math3-c3-s7'])
})

test('别的内容不进账', () => {
  const dir = book({ disk: { 'alg7-c1-s1-n1': 'alg7-c1-s1-n1' }, index: ['alg7-c1-s1-n1'] })
  const r = auditBook('7a', dir, new Set(['alg7-c1-s1-n1', 'english-u01-01']))
  assert.equal(r.db, 1)
  assert.deepEqual(r.notOnDiskButInDb, [])
})

test('三方一致时没有漂移，退出码才是 0', () => {
  const dir = book({ disk: { a: 'a', b: 'b' }, index: ['a', 'b'] })
  const rows = [auditBook('5m', dir, new Set(['a', 'b']))]
  assert.deepEqual(drifted(rows), [])
  assert.match(format(rows), /5m/)
})

test('未入库只是进度，不算漂移', () => {
  const dir = book({ disk: { a: 'a', b: 'b' }, index: ['a', 'b'] })
  const rows = [auditBook('5m', dir, new Set(['a']))]
  assert.deepEqual(rows[0].notPublished, ['b'])
  assert.deepEqual(drifted(rows), [])
})

test('目录的三层都算卡片', () => {
  const ids = tocCardIds({ contents: [
    { kind: 'chapter', lessons: [{ id: 's1', topics: [{ id: 't1' }, { id: 't2' }] }] },
    { kind: 'appendix', id: 'app' },
  ] })
  assert.deepEqual([...ids].sort(), ['app', 's1', 't1', 't2'])
})

test('读不动的 lesson.json 当作没有地址，不要让整册算不出账', () => {
  const dir = mkdtempSync(path.join(tmpdir(), 'ledger-'))
  mkdirSync(path.join(dir, 'lessons', 'broken'), { recursive: true })
  writeFileSync(path.join(dir, 'lessons', 'broken', 'lesson.json'), '{ 这不是 JSON')
  assert.deepEqual([...diskLessons(dir)], [['broken', null]])
  assert.deepEqual([...indexLessons(dir)], [])
})


test('正文页没抽全的课要被认出来，收口页不算', () => {
  // n10 起于印刷页 43，下一张卡起于 46 —— 正文是 43/44/45，46 是两课共用的收口页。
  const cards = new Map([['n10', 43], ['n11', 46]])
  assert.deepEqual(
    truncatedLessons(cards, ['n10'], new Set([43, 44, 45])), [],
    '缺收口页不算截断')
  assert.deepEqual(
    truncatedLessons(cards, ['n10'], new Set([43])),
    [{ id: 'n10', body: 3, missing: [44, 45] }])
})

test('最后一张卡只认它自己起的那页', () => {
  const cards = new Map([['n1', 10], ['last', 20]])
  assert.deepEqual(truncatedLessons(cards, ['last'], new Set([20])), [])
  assert.deepEqual(truncatedLessons(cards, ['last'], new Set()),
    [{ id: 'last', body: 1, missing: [20] }])
})

test('目录里没有页码的卡片不参与截断判断', () => {
  const cards = new Map([['x', null]])
  assert.deepEqual(truncatedLessons(cards, ['x'], new Set()), [])
})

test('备了料但没写出文本的页不算已转写', () => {
  const dir = mkdtempSync(path.join(tmpdir(), 'ledger-pages-'))
  for (const [name, doc] of [
    ['0049', { meta: { printed_page: 43 }, blocks: [{ kind: 'p' }] }],
    ['0050', { meta: { printed_page: 44 }, blocks: [] }],
    ['0051', { meta: {}, blocks: [{ kind: 'p' }] }],
  ]) {
    mkdirSync(path.join(dir, 'pages', name), { recursive: true })
    writeFileSync(path.join(dir, 'pages', name, 'page.json'), JSON.stringify(doc))
  }
  assert.deepEqual([...transcribedPrintedPages(dir)], [43])
})

test('已入库却是截断内容才算漂移，没入库的只是进度', () => {
  const dir = book({ disk: { n10: 'n10' }, index: ['n10'] })
  const rows = [rawAuditBook('7a', dir, new Set(['n10']), EMPTY_TOCS)]
  assert.deepEqual(rows[0].truncated, [], '空目录算不出正文范围')
  assert.deepEqual(drifted(rows), [])
})

test('目录三层的页码都取得到', () => {
  const cards = tocCards({ contents: [
    { kind: 'chapter', lessons: [{ id: 's1', page: 5, topics: [{ id: 't1', page: 6 }] }] },
    { kind: 'appendix', id: 'app', page: 99 },
  ] })
  assert.deepEqual([...cards], [['s1', 5], ['t1', 6], ['app', 99]])
  assert.deepEqual([...tocCardIds({ contents: [{ kind: 'appendix', id: 'app' }] })], ['app'])
})
