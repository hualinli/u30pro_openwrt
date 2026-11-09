// Execute the function extracted from the prepared root, with no radio access.
import { basename } from 'fs';
let fixture, queries;
function readfile(path) {
    return path == '/etc/mu300/model' ? fixture.model : fixture.state;
}
function readlink(path) { return fixture.driver; }
function __phy_is_fullmac(idx) { return fixture.fullmac; }
let nl80211 = {
    const: { NL80211_CMD_GET_INTERFACE: 1, NLM_F_DUMP: 2 },
    request: function(command, flags, args) {
        queries++;
        return [{ ifname: 'idle0' }];
    }
};

// INSERT_PREPARED_FUNCTION

let cases = [
    {name:'F50 AIC', model:'f50pro\n', driver:'../../aicwf_sdio', fullmac:true, state:'down', expected:null, queries:0},
    {name:'other product', model:'u30pro', driver:'../../aicwf_sdio', fullmac:true, state:'down', expected:'idle0', queries:1},
    {name:'other driver', model:'f50pro', driver:'../../brcmfmac', fullmac:true, state:'down', expected:'idle0', queries:1},
    {name:'missing model', model:null, driver:'../../aicwf_sdio', fullmac:true, state:'down', expected:'idle0', queries:1},
    {name:'missing driver', model:'f50pro', driver:null, fullmac:true, state:'down', expected:'idle0', queries:1},
    {name:'active FullMAC', model:'other', driver:'../../other', fullmac:true, state:'up', expected:null, queries:1},
    {name:'SoftMAC', model:'other', driver:'../../other', fullmac:false, state:'down', expected:null, queries:0}
];
for (let item in cases) {
    fixture = item;
    queries = 0;
    if (find_reusable_wdev(0, 'phy0') !== item.expected || queries != item.queries)
        die(`F50 VIF scope failed: ${item.name}\n`);
}
print('PASS 7 F50 Pro VIF scope cases; prepared source, no hardware access\n');
