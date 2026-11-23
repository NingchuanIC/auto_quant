import type {ThemeConfig} from 'antd';

export const workbenchTheme: ThemeConfig = {
  token: {
    fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif',
    colorPrimary: '#252525',
    colorPrimaryHover: '#444444',
    colorPrimaryActive: '#101010',
    colorInfo: '#343434',
    colorSuccess: '#424242',
    colorWarning: '#505050',
    colorError: '#292929',
    colorLink: '#343434',
    colorText: '#1b1b1b',
    colorTextSecondary: '#606060',
    colorTextPlaceholder: '#717171',
    colorBorder: '#cecece',
    colorBorderSecondary: '#e3e3e3',
    colorBgLayout: '#f6f6f6',
    colorBgContainer: '#ffffff',
    controlOutline: 'rgba(0, 0, 0, .12)',
    borderRadius: 8,
    controlHeight: 38,
  },
  components: {
    Button: {fontWeight: 600, defaultShadow: 'none', primaryShadow: 'none'},
    Radio: {buttonSolidCheckedBg: '#262626', buttonSolidCheckedHoverBg: '#404040'},
    Select: {optionSelectedBg: '#ececec', optionSelectedColor: '#171717'},
    Table: {headerBg: '#f4f4f4', rowHoverBg: '#f8f8f8', headerColor: '#4a4a4a'},
  },
};

export const curveStyle = {
  experiment: {stroke: '#181818', strokeWidth: 2.5},
  control: {stroke: '#616161', strokeWidth: 2, strokeDasharray: '7 4'},
  benchmark: {stroke: '#777777', strokeWidth: 2, strokeDasharray: '2 4'},
};
