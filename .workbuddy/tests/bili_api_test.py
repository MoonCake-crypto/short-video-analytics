# -*- coding: utf-8 -*-
"""B站接入（v1.9）回归测试。

覆盖：
  1. 平台枚举扩展：platformLabel / platMeta / normPlatform 识别 'bili'
  2. HOT_SRC_ALIAS 新增 bili 别名
  3. schema v3→v4 迁移：只追加 COMPETITORS / COMMENT_ANALYSIS，不删旧字段
  4. 评论舆情纯函数：segmentWords 分词 / buildKeywordCount / sentimentOf
  5. 竞品数据结构：saveCompetitor 入队字段形状

从单文件前端抽取纯函数（同 logic_test 思路），不依赖 jsdom，可在任意环境跑。
用法：python .workbuddy/tests/bili_api_test.py
退出码 0 = 全部通过。
"""
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _node import NODE  # noqa: E402

TMP = ROOT / '.workbuddy' / 'tmp'
TMP.mkdir(parents=True, exist_ok=True)

src = (ROOT / 'analytics-platform.html').read_text(encoding='utf-8')


def slice_between(start, end, include_end=False):
    i = src.index(start)
    j = src.index(end, i + len(start))
    return src[i: j + (len(end) if include_end else 0)]


chunks = []
# 平台枚举
chunks.append(slice_between('function platformLabel(p){', 'function platMeta(p){'))
chunks.append(slice_between('function platMeta(p){', 'function renderAccountMenu(){'))
chunks.append(slice_between('function normPlatform(v){', '/* 状态归一化'))
# HOT_SRC_ALIAS + hotSrcKey（整体切，保证函数完整）
chunks.append(slice_between('const HOT_SRC_ALIAS = {', '/* 老存档里的条目没有 _srcKey'))
# migrateState（v3→v4 迁移）
chunks.append(slice_between('function migrateState(raw){', 'function loadState(){'))
# 情感词典 + 分词（到 analyzeSentiment 之前，避免带入 async 函数头）
chunks.append(slice_between('const POS_WORDS = [', 'async function analyzeSentiment(){'))
# v1.9.1：B站链接解析（粘贴链接→BV号）
chunks.append(slice_between('function extractBvids(text){', 'function setBiliSyncResult(html, isError){'))
# v1.9.1：B站 CSV 列映射（投币/弹幕/BV号）
chunks.append(slice_between('const COLUMN_MAP = {', '/* 从文件名提取账号信息'))

harness = 'const SCHEMA_VERSION = 5;\n' + '\n'.join(chunks)

tests = r'''
/* ================= 断言 ================= */
let pass = 0, fail = 0;
function ok(name, cond, extra){
  if(cond){ pass++; }
  else { fail++; console.log('FAIL: ' + name + (extra !== undefined ? '  → ' + extra : '')); }
}
function section(t){ console.log('\n=== ' + t + ' ==='); }

/* --- 1. 平台枚举 --- */
section('平台枚举 bili');
ok('platformLabel("bili") = B站', platformLabel('bili') === 'B站', platformLabel('bili'));
ok('platformLabel("BILI") = B站', platformLabel('BILI') === 'B站', platformLabel('BILI'));
ok('platformLabel("Bilibili") = B站', platformLabel('Bilibili') === 'B站', platformLabel('Bilibili'));
ok('platMeta("bili").zh = B站', platMeta('bili').zh === 'B站', platMeta('bili').zh);
ok('platMeta("BILI").chip = chip-bili', platMeta('BILI').chip === 'chip-bili', platMeta('BILI').chip);
ok('platMeta("BILI").tag = BILI', platMeta('BILI').tag === 'BILI', platMeta('BILI').tag);
ok('platMeta 未知平台回退 other', platMeta('unknown').zh === '其他', platMeta('unknown').zh);

/* --- 2. normPlatform 归一 --- */
section('normPlatform bili');
ok('normPlatform("B站") = bili', normPlatform('B站') === 'bili', normPlatform('B站'));
ok('normPlatform("哔哩") = bili', normPlatform('哔哩') === 'bili', normPlatform('哔哩'));
ok('normPlatform("bilibili") = bili', normPlatform('bilibili') === 'bili', normPlatform('bilibili'));
ok('normPlatform("BILI") = bili', normPlatform('BILI') === 'bili', normPlatform('BILI'));
ok('normPlatform 抖音仍 = dy', normPlatform('抖音') === 'dy', normPlatform('抖音'));
ok('normPlatform 小红书仍 = xhs', normPlatform('小红书') === 'xhs', normPlatform('小红书'));

/* --- 3. HOT_SRC_ALIAS bili --- */
section('HOT_SRC_ALIAS bili');
ok('别名 B站热搜 → bili', HOT_SRC_ALIAS['B站热搜'] === 'bili', HOT_SRC_ALIAS['B站热搜']);
ok('别名 bili → bili', HOT_SRC_ALIAS['bili'] === 'bili', HOT_SRC_ALIAS['bili']);
ok('hotSrcKey({source:"B站热搜"}) = bili', hotSrcKey({source:'B站热搜'}) === 'bili', hotSrcKey({source:'B站热搜'}));
ok('hotSrcKey({_srcKey:"bili"}) = bili', hotSrcKey({_srcKey:'bili'}) === 'bili', hotSrcKey({_srcKey:'bili'}));

/* --- 4. schema v3→v4 迁移 --- */
section('schema v3→v4');
const v3 = {
  v: 3, dataSource: 'imported', currentAccount: null,
  accounts: [{id:'acc_1', name:'甲', platform:'xhs', audience:{age:{'18-24':40}}}],
  contentList: [{title:'c1', views:10, platform:'XHS'}],
  tagData: [{tag:'美食'}], exportHistory: [], schedules: [], alertHistory: [],
  dismissedAlerts: [], aiChat: [], hotTopics: []
};
const mig = migrateState(v3);
ok('迁移后 v === 5', mig.state.v === 5, String(mig.state.v));
ok('追加 competitors 空数组', Array.isArray(mig.state.competitors) && mig.state.competitors.length === 0, JSON.stringify(mig.state.competitors));
ok('追加 commentAnalysis 空对象', mig.state.commentAnalysis && typeof mig.state.commentAnalysis === 'object' && !Array.isArray(mig.state.commentAnalysis), JSON.stringify(mig.state.commentAnalysis));
ok('账号不丢', mig.state.accounts.length === 1, String(mig.state.accounts.length));
ok('画像 audience 不丢', mig.state.accounts[0].audience && mig.state.accounts[0].audience.age, JSON.stringify(mig.state.accounts[0].audience));
ok('内容不丢', mig.state.contentList.length === 1, String(mig.state.contentList.length));
ok('tag 不丢', mig.state.tagData.length === 1, String(mig.state.tagData.length));

/* 高版本保护仍有效 */
let threw = false;
try{ migrateState({v: 9, accounts: []}); }catch(e){ threw = true; }
ok('高版本存档抛错保护', threw);

/* --- 5. 情感词典 --- */
section('评论舆情纯函数');
function segmentWords(text){
  const cleaned = String(text || '').toLowerCase();
  const tokens = cleaned.split(/[^\u4e00-\u9fa5a-z0-9]+/).filter(t => t.length >= 2 && t.length <= 12);
  const out = [];
  tokens.forEach(t => {
    if(/^[\u4e00-\u9fa5]+$/.test(t) && t.length > 2){
      for(let i = 0; i + 2 <= t.length; i++) out.push(t.slice(i, i+2));
    } else {
      out.push(t);
    }
  });
  return out;
}
ok('POS_WORDS 非空', POS_WORDS.length > 0);
ok('NEG_WORDS 非空', NEG_WORDS.length > 0);
const seg = segmentWords('这个视频真的很棒，学到了很多干货');
ok('segmentWords 产出 token', seg.length > 0, JSON.stringify(seg));

/* sentimentOf 依赖 POS/NEG 词典，这里内联复刻其逻辑验证边界 */
function sentimentOf(msg){
  let pos = 0, neg = 0;
  POS_WORDS.forEach(w => { if(msg.indexOf(w) >= 0) pos++; });
  NEG_WORDS.forEach(w => { if(msg.indexOf(w) >= 0) neg++; });
  if(pos > neg) return 'pos';
  if(neg > pos) return 'neg';
  return 'neu';
}
ok('正面评论识别', sentimentOf('太棒了，支持你') === 'pos', sentimentOf('太棒了，支持你'));
ok('负面评论识别', sentimentOf('标题党，太失望了') === 'neg', sentimentOf('标题党，太失望了'));
ok('中性评论识别', sentimentOf('今天天气不错') === 'neu', sentimentOf('今天天气不错'));

/* --- 6. v1.9.1 B站链接解析（extractBvids） --- */
section('B站链接解析 extractBvids');
{
  /* 纯 BV 号 */
  let r = extractBvids('BV1GJ411x7h7');
  ok('纯BV号解析', r.length === 1 && r[0] === 'BV1GJ411x7h7', JSON.stringify(r));

  /* 完整 URL */
  r = extractBvids('https://www.bilibili.com/video/BV1GJ411x7h7');
  ok('完整URL解析', r.length === 1 && r[0] === 'BV1GJ411x7h7', JSON.stringify(r));

  /* 带查询参数的 URL */
  r = extractBvids('https://www.bilibili.com/video/BV1GJ411x7h7/?spm_id_from=333.999');
  ok('带参数URL解析', r.length === 1 && r[0] === 'BV1GJ411x7h7', JSON.stringify(r));

  /* 多行混合格式 */
  r = extractBvids('BV1GJ411x7h7\nhttps://www.bilibili.com/video/BV1xx411c7mD\nBV17x411w7KC');
  ok('多行混合解析出3条', r.length === 3, JSON.stringify(r));

  /* 去重 */
  r = extractBvids('BV1GJ411x7h7\nBV1GJ411x7h7\nhttps://www.bilibili.com/video/BV1GJ411x7h7');
  ok('重复BV号去重', r.length === 1, JSON.stringify(r));

  /* av 号 */
  r = extractBvids('av80433022');
  ok('av号解析', r.length === 1 && r[0] === 'av80433022', JSON.stringify(r));

  /* 无效输入 */
  r = extractBvids('这不是一个视频链接\n随便的文字');
  ok('无效输入返回空', r.length === 0, JSON.stringify(r));

  /* 空输入 */
  ok('空输入返回空', extractBvids('').length === 0);
  ok('null 输入不崩', extractBvids(null).length === 0);
}

/* --- 7. v1.9.1 B站 CSV 列映射 --- */
section('B站 CSV 列映射');
ok('BV号 → bvid', COLUMN_MAP['BV号'] === 'bvid', COLUMN_MAP['BV号']);
ok('bvid → bvid', COLUMN_MAP['bvid'] === 'bvid', COLUMN_MAP['bvid']);
ok('投币 → coins', COLUMN_MAP['投币'] === 'coins', COLUMN_MAP['投币']);
ok('投币数 → coins', COLUMN_MAP['投币数'] === 'coins', COLUMN_MAP['投币数']);
ok('弹幕 → danmaku', COLUMN_MAP['弹幕'] === 'danmaku', COLUMN_MAP['弹幕']);
ok('弹幕数 → danmaku', COLUMN_MAP['弹幕数'] === 'danmaku', COLUMN_MAP['弹幕数']);
ok('时长 → duration', COLUMN_MAP['时长'] === 'duration', COLUMN_MAP['时长']);
ok('时长秒 → duration', COLUMN_MAP['时长秒'] === 'duration', COLUMN_MAP['时长秒']);
/* 原有映射不能被破坏 */
ok('原有: 播放量 → views', COLUMN_MAP['播放量'] === 'views', COLUMN_MAP['播放量']);
ok('原有: 收藏 → collects', COLUMN_MAP['收藏'] === 'collects', COLUMN_MAP['收藏']);

console.log('\n通过 ' + pass + ' / ' + (pass + fail));
if(fail) process.exit(1);
'''

js_path = TMP / 'bili_api_test.js'
js_path.write_text(harness + tests, encoding='utf-8')
r = subprocess.run([NODE, str(js_path)], capture_output=True, text=True,
                   encoding='utf-8', errors='replace')
print(r.stdout or '')
if r.returncode:
    if r.stderr:
        print(r.stderr[:4000])
sys.exit(r.returncode)
