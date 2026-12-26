"""Kakashi's copied ultimate / R rules, part 5. Only for the tanks in TANKS."""
import struct
from bangbang.engine.combat_math import D

TANKS=(86,87,88,89,90,91,92,93,94,95,96,97,98,99,100)


def caocao_ult_target_death(self,target,now):
    # Release hostage / stop dash only; refreshing R's aura on kill is R's passive.
    packets=[]
    if self.hostage and self.hostage['target']==target.id:packets+=self._release(now)
    if self.dash and self.dash['target']==target.id:packets+=self.interrupt(now)
    return packets


def kirito_ult_handle(self,message,payload):
    # Borrowed view is not self.arena.actors[self.id], so validate input_open on _host.
    if message==514 and len(payload)>=8 and self.vanish and self.vanish['slot']==2:
        now=self.clock();pk=self.arena.pk
        if (not self.arena.input_open(now,self._host)
                or pk and not self.arena.tank_test and now>=pk['end']):
            return self.arena.tick(now)
        scene_id,x,y=struct.unpack_from('<Ihh',payload)
        if scene_id==self.scene_id:self.vanish['dest']=(x,y)
        return self.arena.tick(self.clock())
    return self._donor.handle(self,message,payload)


def panther_r_handle(self,message,payload):
    # Borrowed view is not self.arena.actors[self.id], so validate input_open on _host.
    if message==514:
        now=self.clock()
        packets=self.arena.tick(now)
        if not self.arena.input_open(now,self._host):return packets
        if len(payload)==8 and self.combo and self.combo['kind']=='r' and self.alive:
            scene_id,x,y=struct.unpack('<Ihh',payload)
            if scene_id==self.scene_id and (x,y)!=self.position_at(now):
                self.combo['aim']=(x,y)
        return packets
    return self._donor.handle(self,message,payload)


def simayi_r_reduce(self,now,generation):
    # SimaOrb calls owner._reduce directly outside _run_other; apply 10% refund to Kakashi's Space/R.
    if not self.alive or self.generation!=generation:return []
    packets=[]
    for slot in (2,10):
        end=self._host.cooldowns[slot]
        if end>now:
            self._host.cooldowns[slot]=now+round((end-now)*D('.9'))
            packets.append(self._host._cooldown(slot))
    return packets


def simayi_r_new_orb(self,pos,power,generation,now):
    # SimaOrb.sima_orb_push spawns new orbs outside _run_other, so tag borrow_session here.
    before=set(self.arena.actors)
    packets=self._donor._new_orb(self,pos,power,generation,now)
    for ident in set(self.arena.actors)-before:
        actor=self.arena.actors[ident]
        if actor.info.get('owner')==self.id:actor.info['borrow_session']=self._session['serial']
    return packets


# Short tank number -> replaced methods, merged over borrowed_e_rules' own tables.
ULT_RULES={91:dict(on_target_death=caocao_ult_target_death),96:dict(handle=kirito_ult_handle)}
R_RULES={98:dict(_reduce=simayi_r_reduce,_new_orb=simayi_r_new_orb),100:dict(handle=panther_r_handle)}
# Short tank numbers: refuse the copy, or lift an entry of borrowed_e_rules.NO_R.
BLOCK_ULT=()
BLOCK_R=()
ALLOW_R=()
