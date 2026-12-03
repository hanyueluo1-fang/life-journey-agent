// login：拉出当前调用者的 openid，同时保证 yima_users 里有一条档案
const cloud = require('wx-server-sdk');
cloud.init({ env: cloud.DYNAMIC_CURRENT_ENV });
const db = cloud.database();

exports.main = async () => {
  const { OPENID } = cloud.getWXContext();
  const now = new Date();
  const users = db.collection('yima_users');
  const existing = await users.where({ _openid: OPENID }).limit(1).get();
  if (!existing.data.length) {
    await users.add({
      data: {
        _openid: OPENID,
        nickName: '微信用户',
        avatarUrl: '',
        createdAt: now,
        updatedAt: now
      }
    });
  }
  return { openid: OPENID };
};
