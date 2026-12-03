// bootstrap：小程序启动首屏拿 user + settings，同时确保 yima_users 里有档案
const cloud = require('wx-server-sdk');
cloud.init({ env: cloud.DYNAMIC_CURRENT_ENV });
const db = cloud.database();

function stripInternalFields(doc) {
  if (!doc) return doc;
  const { _id, _openid, createdAt, updatedAt, ...rest } = doc;
  return rest;
}

exports.main = async () => {
  const { OPENID } = cloud.getWXContext();
  const now = new Date();

  // 确保 yima_users 至少有一条档案
  const users = db.collection('yima_users');
  const userDoc = await users.where({ _openid: OPENID }).limit(1).get();
  let user;
  if (!userDoc.data.length) {
    await users.add({
      data: {
        _openid: OPENID,
        nickName: '微信用户',
        avatarUrl: '',
        createdAt: now,
        updatedAt: now
      }
    });
    user = { openid: OPENID, nickName: '微信用户', avatarUrl: '' };
  } else {
    const doc = userDoc.data[0];
    user = {
      openid: OPENID,
      nickName: doc.nickName || '微信用户',
      avatarUrl: doc.avatarUrl || ''
    };
  }

  // settings 允许不存在，返回 null 让前端走"首次设置"路径
  const settingsDoc = await db.collection('yima_settings').where({ _openid: OPENID }).limit(1).get();
  const settings = settingsDoc.data.length ? stripInternalFields(settingsDoc.data[0]) : null;

  return { user, settings };
};
