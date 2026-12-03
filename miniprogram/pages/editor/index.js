const app = getApp();
const { formatDate } = require('../../lib/date');
const share = require('../../utils/share');

Page({
  data: {
    date: '',
    type: '',
    title: '编辑记录',
    isFuture: false,
    futureHint: '',
    periodOptions: [
      { label: '无', value: '' },
      { label: '开始', value: 'start' },
      { label: '进行中', value: 'ongoing' },
      { label: '结束', value: 'end' }
    ],
    flowOptions: ['未填', '少', '中', '多'],
    moodOptions: ['未填', '平静', '一般', '疲惫', '愉快'],
    symptomOptions: ['痛感', '疲惫', '腹胀', '情绪波动'],
    periodIndex: 0,
    flowIndex: 0,
    moodIndex: 0,
    form: {
      periodPhase: '',
      flowLevel: '',
      pain: '',
      temperature: '',
      mood: '',
      moodLabel: '',
      symptoms: [],
      note: ''
    }
  },

  onShow() {
    share.enableShareMenu();
  },

  onLoad(options) {
    const date = options.date || formatDate(new Date());
    const type = options.type || 'note';
    const preset = this.resolvePreset(type);
    // 未来日期直接拒绝进入编辑页（兜底拦截）——避免任何漏网写入
    const todayKey = formatDate(new Date());
    const isFuture = Boolean(date) && date > todayKey;
    this.setData({
      date,
      type,
      title: this.resolveTitle(type),
      isFuture,
      futureHint: isFuture ? `${date} 是未来日期，不支持编辑记录` : '',
      ...preset
    });
  },

  resolvePreset(type) {
    switch (type) {
      case 'period':
        return {
          periodIndex: 1,
          form: {
            periodPhase: 'start',
            isPeriod: true,
            isPeriodStart: true,
            isPeriodEnd: false,
            flowLevel: '中',
            pain: '2',
            temperature: '',
            mood: '一般',
            moodLabel: '一般',
            symptoms: ['痛感'],
            note: ''
          }
        };
      case 'symptoms':
        return {
          form: {
            periodPhase: '',
            flowLevel: '',
            pain: '2',
            temperature: '',
            mood: '',
            moodLabel: '',
            symptoms: ['痛感'],
            note: ''
          }
        };
      case 'mood':
        return {
          moodIndex: 1,
          form: {
            periodPhase: '',
            flowLevel: '',
            pain: '',
            temperature: '',
            mood: '平静',
            moodLabel: '平静',
            symptoms: [],
            note: ''
          }
        };
      case 'temperature':
        return {
          form: {
            periodPhase: '',
            flowLevel: '',
            pain: '',
            temperature: '36.8',
            mood: '',
            moodLabel: '',
            symptoms: [],
            note: ''
          }
        };
      default:
        return {
          form: {
            periodPhase: '',
            flowLevel: '',
            pain: '',
            temperature: '',
            mood: '',
            moodLabel: '',
            symptoms: [],
            note: ''
          }
        };
    }
  },

  resolveTitle(type) {
    const map = {
      period: '姨妈时间',
      symptoms: '症状',
      mood: '心情',
      temperature: '体温',
      note: '日记'
    };
    return map[type] || '编辑记录';
  },

  onInput(event) {
    const field = event.currentTarget.dataset.field;
    this.setData({
      [`form.${field}`]: event.detail.value
    });
  },

  onPeriodChange(event) {
    const periodIndex = Number(event.detail.value);
    const periodPhase = this.data.periodOptions[periodIndex].value;
    this.setData({
      periodIndex,
      'form.periodPhase': periodPhase,
      'form.isPeriod': Boolean(periodPhase),
      'form.isPeriodStart': periodPhase === 'start',
      'form.isPeriodEnd': periodPhase === 'end'
    });
  },

  onFlowChange(event) {
    const flowIndex = Number(event.detail.value);
    const flowOptions = this.data.flowOptions;
    this.setData({
      flowIndex,
      'form.flowLevel': flowIndex === 0 ? '' : flowOptions[flowIndex]
    });
  },

  onMoodChange(event) {
    const moodIndex = Number(event.detail.value);
    const mood = this.data.moodOptions[moodIndex];
    this.setData({
      moodIndex,
      'form.mood': moodIndex === 0 ? '' : mood,
      'form.moodLabel': moodIndex === 0 ? '' : mood
    });
  },

  toggleSymptom(event) {
    const label = event.currentTarget.dataset.label;
    const symptoms = this.data.form.symptoms.slice();
    const index = symptoms.indexOf(label);
    if (index > -1) {
      symptoms.splice(index, 1);
    } else {
      symptoms.push(label);
    }
    this.setData({
      'form.symptoms': symptoms
    });
  },

  async save() {
    if (this.data.isFuture) {
      wx.showToast({ title: '未来日期不允许保存', icon: 'none' });
      return;
    }
    await app.saveRecord({
      date: this.data.date,
      ...this.data.form
    });
    wx.showToast({
      title: '已保存',
      icon: 'success'
    });
    wx.navigateBack();
  },

  onShareAppMessage() {
    return share.getShareMessage();
  },

  onShareTimeline() {
    return share.getShareMessage();
  }
});
