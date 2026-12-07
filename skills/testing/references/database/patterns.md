# 验收场景模板

## 1. upsert（同日重复保存）

```sql
-- 造数：同日两次保存，期望 1 行
SELECT date, isPeriodStart, sportsDetail FROM records WHERE _openid='<测试号>' AND date='2026-12-02';
-- 期望：1 行，minutes 为第二次的值，其他字段不被覆盖
```

## 2. 跨表同步（经期开始 → settings）

```sql
SELECT isPeriodStart FROM records WHERE _openid='<测试号>' AND date='2026-12-02';
SELECT lastPeriodStart FROM settings WHERE _openid='<测试号>';
-- 期望：records=1，settings=2026-12-02
```

## 3. 额度扣减

```sql
INSERT INTO chat_quota (_openid, period, used, limit_, updatedAt) VALUES (..., 0, 100, NOW());
-- 连续 6 次 /chat；期望前 6 次 200，used 递增
SELECT used, limit_ FROM chat_quota WHERE _openid='<测试号>';
-- 期望：used=6，limit_=100（执行按行内 limit_，不是代码常量）
```

## 4. reset 只删自己

```sql
-- 造数后
SELECT COUNT(*) FROM records WHERE _openid='<测试号>';   -- 2
SELECT COUNT(*) FROM records WHERE _openid='<真实用户>'; -- 38
-- 调 POST /records/reset（测试号 token）
SELECT COUNT(*) FROM records WHERE _openid='<测试号>';   -- 0
SELECT COUNT(*) FROM records WHERE _openid='<真实用户>'; -- 38（不变）
```

## 5. 成本落库（chat_log.tokens）

```sql
SELECT question, tokens FROM chat_log WHERE _openid='<测试号>' ORDER BY createdAt DESC LIMIT 1;
-- 期望：tokens > 0（真实 LLM 调用）
```

## 6. 清理模板

```sql
DELETE FROM chat_log     WHERE _openid='<测试号>';
DELETE FROM chat_quota   WHERE _openid='<测试号>';
DELETE FROM chat_api_key WHERE _openid='<测试号>';
DELETE FROM records      WHERE _openid='<测试号>';
DELETE FROM settings     WHERE _openid='<测试号>';
DELETE FROM users        WHERE _openid='<测试号>';
```
