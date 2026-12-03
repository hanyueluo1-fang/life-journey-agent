const DATA_SOURCE_STORAGE_KEY = 'yima.dataSource';

function useDemoDataSource(wxMock) {
  const originalGetStorageSync = wxMock.getStorageSync;
  if (typeof originalGetStorageSync !== 'function') {
    throw new TypeError('wxMock.getStorageSync must be a function');
  }

  wxMock.getStorageSync = (key) => {
    if (key === DATA_SOURCE_STORAGE_KEY) {
      return 'demo';
    }
    return originalGetStorageSync.call(wxMock, key);
  };
  return wxMock;
}

module.exports = { useDemoDataSource };
