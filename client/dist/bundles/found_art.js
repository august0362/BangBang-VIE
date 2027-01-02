// Pictures the original client files lacked, found later in other copies of the game. Art: art_src/found.
// Each one only fills an empty place: a picture the game already has is never replaced.
import {art} from "./art.js?v=1";

// Item picture of the original item table -> our file.
const ICONS = {
  "guanyu_syk.png": "icon_guanyu_syk.png",
  "huamulan_pf_lock01.png": "icon_huamulan_pf_lock01.png",
  "icon_upitem_e_01.png": "icon_icon_upitem_e_01.png",
  "shanjing_syk.png": "icon_shanjing_syk.png",
  "shengyong_syk.png": "icon_shengyong_syk.png",
  "shiguangnvshenegg.png": "icon_shiguangnvshenegg.png",
  "tankehunpo.png": "icon_tankehunpo.png",
  "tankejingshi.png": "icon_tankejingshi.png",
  "tankezhixin.png": "icon_tankezhixin.png",
  "youying_pf_lock01.png": "icon_youying_pf_lock01.png",
  "zhouniantouzi.png": "icon_zhouniantouzi.png",
  "abaoegg.png": "icon_abaoegg.png",
  "aisha_pf_lock01.png": "icon_aisha_pf_lock01.png",
  "boshi_syk.png": "icon_boshi_syk.png",
  "boy252.png": "icon_boy252.png",
  "caocao_syk.png": "icon_caocao_syk.png",
  "chaoren_pf_lock13.png": "icon_chaoren_pf_lock13.png",
  "dabai_syk.png": "icon_dabai_syk.png",
  "degula_syk.png": "icon_degula_syk.png",
  "diaochan01.png": "icon_diaochan01.png",
  "double_jb_day_t.png": "icon_double_jb_day_t.png",
  "douwa_pf_lock10.png": "icon_douwa_pf_lock10.png",
  "eggbox_02.png": "icon_eggbox_02.png",
  "eggbox_03.png": "icon_eggbox_03.png",
  "feiyiegg.png": "icon_feiyiegg.png",
  "gangtieegg.png": "icon_gangtieegg.png",
  "gift_angel.png": "icon_gift_angel.png",
  "gift_duxie.png": "icon_gift_duxie.png",
  "gift_heianqishi.png": "icon_gift_heianqishi.png",
  "gift_houyi.png": "icon_gift_houyi.png",
  "gift_minions.png": "icon_gift_minions.png",
  "gift_nanguache.png": "icon_gift_nanguache.png",
  "gift_qingtianzhu.png": "icon_gift_qingtianzhu.png",
  "gift_renyugongzhu.png": "icon_gift_renyugongzhu.png",
  "gift_shouwangqishi.png": "icon_gift_shouwangqishi.png",
  "gift_tianma.png": "icon_gift_tianma.png",
  "gift_wukong.png": "icon_gift_wukong.png",
  "gift_zhaoyun.png": "icon_gift_zhaoyun.png",
  "guanyu_pf_lock10.png": "icon_guanyu_pf_lock10.png",
  "haiwang_syk.png": "icon_haiwang_syk.png",
  "haiyao_syk.png": "icon_haiyao_syk.png",
  "heianqishieegg.png": "icon_heianqishieegg.png",
  "heianqishi_pf_lock11.png": "icon_heianqishi_pf_lock11.png",
  "heibao_syk.png": "icon_heibao_syk.png",
  "houyi_syk.png": "icon_houyi_syk.png",
  "huamulan_pf_lock10.png": "icon_huamulan_pf_lock10.png",
  "huamulan_syk.png": "icon_huamulan_syk.png",
  "icon_upitem_f_06.png": "icon_icon_upitem_f_06.png",
  "jinmu_syk.png": "icon_jinmu_syk.png",
  "jinshanshan_syk.png": "icon_jinshanshan_syk.png",
  "kuangsantyk.png": "icon_kuangsantyk.png",
  "lanpangzi_syk.png": "icon_lanpangzi_syk.png",
  "laowan_syk.png": "icon_laowan_syk.png",
  "liao_syk.png": "icon_liao_syk.png",
  "longtaizi_syk.png": "icon_longtaizi_syk.png",
  "lvbu_syk.png": "icon_lvbu_syk.png",
  "lvjuren_pf_lock12.png": "icon_lvjuren_pf_lock12.png",
  "meidusha_syk.png": "icon_meidusha_syk.png",
  "mingwang_syk.png": "icon_mingwang_syk.png",
  "nangua_syk.png": "icon_nangua_syk.png",
  "nazi_syk.png": "icon_nazi_syk.png",
  "nezha_syk.png": "icon_nezha_syk.png",
  "niumo_syk.png": "icon_niumo_syk.png",
  "qiaobaegg.png": "icon_qiaobaegg.png",
  "qiyu_syk.png": "icon_qiyu_syk.png",
  "saiya_pf_lock10.png": "icon_saiya_pf_lock10.png",
  "sanli_syk.png": "icon_sanli_syk.png",
  "shengdan_syk.png": "icon_shengdan_syk.png",
  "shiguangnvshen_syk.png": "icon_shiguangnvshen_syk.png",
  "shuren_syk.png": "icon_shuren_syk.png",
  "simaegg.png": "icon_simaegg.png",
  "sima_syk.png": "icon_sima_syk.png",
  "spray02.png": "icon_spray02.png",
  "spray05_t.png": "icon_spray05_t.png",
  "spray07_t.png": "icon_spray07_t.png",
  "suolong_syk.png": "icon_suolong_syk.png",
  "tianqiegg.png": "icon_tianqiegg.png",
  "tianqi_syk.png": "icon_tianqi_syk.png",
  "tianshiegg.png": "icon_tianshiegg.png",
  "tianshi_syk.png": "icon_tianshi_syk.png",
  "tongren_syk.png": "icon_tongren_syk.png",
  "vip_coin.png": "icon_vip_coin.png",
  "xingjue_syk.png": "icon_xingjue_syk.png",
  "yadianna_syk.png": "icon_yadianna_syk.png",
  "yankai_pf_lock01.png": "icon_yankai_pf_lock01.png",
  "yaohu_syk.png": "icon_yaohu_syk.png",
  "yemo_syk.png": "icon_yemo_syk.png",
  "yeyi_syk.png": "icon_yeyi_syk.png",
  "yinbi.png": "icon_yinbi.png",
  "yinbi8888.png": "icon_yinbi8888.png",
  "yinghen_syk.png": "icon_yinghen_syk.png",
  "yingren_syk.png": "icon_yingren_syk.png",
  "zhaoyun_syk.png": "icon_zhaoyun_syk.png",
  "zhouyu_syk.png": "icon_zhouyu_syk.png",
  "zhuge_syk.png": "icon_zhuge_syk.png",
  "zuozhutyk.png": "icon_zuozhutyk.png",
  "zuqiuxiaozi_pf_lock01.png": "icon_zuqiuxiaozi_pf_lock01.png"
};
// Title (honour) id -> our file.
const TITLES = {
  "1": "title_honor01.png",
  "10100": "title_sy01.png",
  "10107": "title_tank03.png",
  "10113": "title_tank09.png",
  "10120": "title_tank16.png",
  "10138": "title_tank34.png",
  "10144": "title_tank41.png",
  "10145": "title_tank42.png",
  "10162": "title_tanklanpangzi.png",
  "10165": "title_tankboshi.png",
  "10178": "title_tanklongtaizi.png",
  "10184": "title_tankheibao.png",
  "10187": "title_tankniumo.png",
  "10188": "title_tankyinghen.png",
  "10189": "title_tankliao.png",
  "10192": "title_tankyingren.png",
  "10197": "title_tankshiguangnvshen.png"
};

export function installFoundArt(assets) {
  const fill = (key, file) => assets.resources.get(key) || assets.resources.set(key, art(`found/${file}`));
  for (const [name, file] of Object.entries(ICONS)) fill(`zh_CN/icon/item/${name}`, file);
  const {honors} = assets.loadingPresentation ?? {};
  if (honors) for (const [id, file] of Object.entries(TITLES)) {
    honors[id] ??= {key: `loading.honor${id}`};
    fill(honors[id].key, file);
  }
  // The timed copies of a background have no pictures of their own: borrow those of the permanent one.
  const decorations = assets.accountPresentation?.decorations ?? {}, slots = ["bigKey", "iconKey", "smallKey", "smallLegacyKey", "hallKey"];
  const theme = id => assets.garage?.items?.[id]?.icon;
  for (const [id, row] of Object.entries(decorations)) {
    if (slots.some(slot => row[slot])) continue;
    const twin = Object.entries(decorations).find(([other, full]) => theme(id) && theme(other) === theme(id) && slots.some(slot => full[slot]))?.[1];
    if (twin) for (const slot of slots) row[slot] = twin[slot];
  }
}
