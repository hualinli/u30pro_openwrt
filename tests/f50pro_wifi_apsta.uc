// Exercise policy extracted from the prepared OpenWrt files with a simulated radio.
let caps, indexes = {'/sys/class/ieee80211/phy0/index':'0\n'};
let starts=0, stops=0, switches=0, generated=null;
let libubus={STATUS_INVALID_ARGUMENT:2,STATUS_UNKNOWN_ERROR:9};
function readfile(p) { return indexes[p]; }
let nl80211={const:{NL80211_CMD_GET_WIPHY:1},request:function(cmd,flags,args){
    if(cmd!=1 || flags!=0 || args.wiphy!=0)die('Unexpected PHY capability request');
    return caps;
}};
// APSTA_CAPABILITIES
function ap_flag(data) { return /* APSTA_AP_DISABLED */; }
function phy_name(p,r) {return p;}
function iface_gen_config(c, disabled) {generated={channel:c.radio.channel,disabled};return 'inline';}
function iface_freq_info(iface,c,p) {return {frequency:p.frequency};}
let iface={stop:function(){stops++;},start:function(){starts++;return true;},switch_channel:function(){switches++;return true;}};
let config={radio:{channel:36},bss:[{ifname:'wlan0'}]};
let hostapd={data:{config:{phy0:config}},interfaces:{phy0:iface},add_iface:function(){return 0;}};
// APSTA_CREATE
let policy = { apsta_state: { /* APSTA_EVENTS */ } };
let phyinfo={wiphy_bands:[{freqs:[{freq:2412}]},{freqs:[{freq:5180},{freq:5745,disabled:true}]}]};
function wiphy_info(p) {return phyinfo;}
function wiphy_band(p,b) {return b=='2g' ? p.wiphy_bands[0] : b=='5g' ? p.wiphy_bands[1] : null;}
// APSTA_FREQUENCIES
function scan_config(data, interface) {
// APSTA_SCAN
}
function check(value,message) {if(!value)die(message);}
function combo(channels,limits) {return {maxnum:2,num_channels:channels,limits};}
let separate=[{max:1,types:{ap:true}},{max:1,types:{managed:true}}];
function event(up,frequency) {return policy.apsta_state.call({args:{phy:'phy0',radio:-1,up,frequency,csa:true}});}
caps={interface_combinations:[combo(3,separate)]};
check(phy_supports_ap_sta_mcc('phy0.0'),'physical PHY behind radio suffix');
check(!ap_flag({phy:'phy0',ap_start_disabled:true}),'MCC generator must not disable AP while waiting for STA');
let data={phy:'phy0',config:{band:'2g'}};
scan_config(data,{config:{mode:'sta'}});
check(join(',',data.config.scan_list)=='2412,5180','MCC scans both legal bands, omitting disabled 149');
data.config.scan_list=[5180];scan_config(data,{config:{mode:'sta'}});
check(join(',',data.config.scan_list)=='5180','explicit user scan list is preserved');
phyinfo.wiphy_bands[1].freqs[1].disabled=false;
data.config.scan_list=null;scan_config(data,{config:{mode:'sta'}});
check(join(',',data.config.scan_list)=='2412,5180,5745','149 included only when kernel allows it');
check(iface_add('phy0',config,{state:'COMPLETED',frequency:5745}),'AP creation with a connected STA');
check(generated.channel==36 && !generated.disabled,'MCC AP starts on its own configured channel');
for(let upstream in [5180,5745,2412]) {
 check(event(false,0)==0,'scanning or failed authentication');
 check(event(true,upstream)==0,'STA association on same, other or different-band channel');
}
check(!starts && !stops && !switches,'MCC must not stop or retune AP or bypass its country settings');
caps={interface_combinations:[combo(1,separate)]};
check(!phy_supports_ap_sta_mcc('phy0'),'single-channel radio');
check(ap_flag({phy:'phy0',ap_start_disabled:true}),'SCC generator preserves its deferred-start flag');
data.config.scan_list=null;scan_config(data,{config:{mode:'sta'}});
check(join(',',data.config.scan_list)=='2412','SCC retains its configured band');
check(wiphy_frequencies('phy0','6g',0)==null,'unsupported band exits before using radio ranges');
phyinfo=null;
check(wiphy_frequencies('phy0','2g',0)==null,'missing PHY returns safely with configured band');
check(wiphy_frequencies('phy0',null,0)==null,'missing PHY returns safely without configured band');
check(iface_add('phy0',config,{state:'COMPLETED',frequency:5180}),'SCC AP creation');
check(generated.disabled && starts==1,'SCC creation retains existing follow-STA path');
event(false,0);event(true,5180);
check(stops==1 && switches==1,'SCC stop and CSA preserved');
caps={interface_combinations:[combo(3,[{max:1,types:{ap:true,managed:true}}])]};
check(!phy_supports_ap_sta_mcc('phy0'),'one shared slot cannot run both roles');
caps={interface_combinations:[combo(3,[{max:2,types:{ap:true,managed:true}}])]};
check(phy_supports_ap_sta_mcc('phy0'),'two shared slots can run both roles');
caps={interface_combinations:[combo(3,[{max:2,types:{ap:true}}]),combo(3,[{max:2,types:{managed:true}}])]};
check(!phy_supports_ap_sta_mcc('phy0'),'roles must fit the same combination');
caps={interface_combinations:[{maxnum:1,num_channels:3,limits:separate}]};
check(!phy_supports_ap_sta_mcc('phy0'),'cannot exceed total interface limit');
caps=null;check(!phy_supports_ap_sta_mcc('phy0'),'missing capability does not enable MCC');
check(!phy_supports_ap_sta_mcc('missing'),'missing PHY does not enable MCC');
print('PASS real APSTA policy: same/other/band channels, missing uplink, MCC creation, SCC behavior and capacity limits\n');
