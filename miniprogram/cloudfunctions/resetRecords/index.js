// resetRecords：硬删当前用户 records + settings；用户档案 yima_users 保留
// 上线后 profile 页移除了「清空测试数据」按钮，本函数保留以备客服工单 / 未来"删除我的数据"入口
const cloud = require('wx-server-sdk');
cloud.init({ env: cloud.DYNAMIC_CURRENT_ENV });
const db = cloud.database();

exports.main = async () => {
  const { OPENID } = cloud.getWXContext();

  // where + remove 只能删自己的行（用 _openid 严格约束）
  await db.collection('yima_records').where({ _openid: OPENID }).remove();
  await db.collection('yima_settings').where({ _openid: OPENID }).remove();

  return {
    user: { openid: OPENID },
    settings: null,
    records: []
  };
};
