// Before 82_config_generate: retain valid board metadata and all user configuration.
import * as fs from 'fs';
const root=getenv('UNISOC_BOARD_ROOT') || '';
const config=root+'/etc/board.json';
let meta=fs.lstat(config);
if(!meta || meta.type!='file')exit(0);
let valid=false;
if(meta.size>0 && meta.size<=1048576) {
    try {valid=type(json(fs.readfile(config)))=='object';} catch(e) {}
}
if(valid)exit(0);
if(meta.size==0) {
    if(!fs.unlink(config))die('Cannot remove empty board.json\n');
} else {
    let suffix=fs.readlink('/proc/self') || 'preinit', backup=config+'.corrupt.'+suffix;
    while(fs.lstat(backup))backup+='~';
    if(!fs.rename(config,backup))die('Cannot preserve corrupt board.json\n');
}
print('board.json was empty or invalid; OpenWrt regenerates it before DHCP defaults\n');
