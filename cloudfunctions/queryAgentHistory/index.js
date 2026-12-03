const cloud = require('wx-server-sdk');
const { createHandler } = require('./history');

cloud.init({ env: cloud.DYNAMIC_CURRENT_ENV });

exports.main = createHandler(cloud.database(), {
  openid: process.env.AGENT_HISTORY_OWNER_OPENID,
  tokenHash: process.env.AGENT_HISTORY_TOKEN_SHA256,
});
