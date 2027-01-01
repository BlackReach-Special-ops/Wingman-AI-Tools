"""Mock the v3 facade; no game, network, actual speech or AI used."""
import asyncio, importlib.util, json, sys, tempfile, time, types, unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from types import SimpleNamespace as N

class Skill:
    def __init__(self, config, settings, wingman):
        self.wingman=wingman
        self.log=N(warning=Mock())
    async def prepare(self): pass
    async def unload(self): pass
    def get_generated_files_dir(self): return self.wingman.temp

base=types.ModuleType('skills.skill_base'); base.Skill=Skill; base.tool=lambda **kw: lambda f:f
enums=types.ModuleType('api.enums'); enums.SpeechPriority=N(BACKGROUND='background')
sys.modules['skills.skill_base']=base; sys.modules['api.enums']=enums
path=Path(__file__).resolve().parents[2]/'skills/verse_chronicles/main.py'
spec=importlib.util.spec_from_file_location('chronicles',path); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.sub=N(unsubscribe=Mock())
        self.game=N(available=True,environment='LIVE',on=Mock(return_value=self.sub),state=lambda:{})
        self.telemetry=N(available=False,live=False,on=Mock(return_value=self.sub))
        self.hud=N(chat_enabled=True,show_message=AsyncMock(return_value=True))
        self.tts=N(speak=AsyncMock(return_value=True))
        w=N(name='Computer',temp=self.tmp.name,sc_gamelog=self.game,sc_telemetry=self.telemetry,hud=self.hud,tts=self.tts,
            local_ai=N(available=True,generate=AsyncMock(return_value='A new contract awaits.')),ai=N(generate=AsyncMock()),
            audio=N(is_playing=False),conversation=N(user_busy=False),language=N(name='English'))
        self.s=mod.VerseChronicles(None,None,w); await self.s.prepare()
    async def asyncTearDown(self):
        await self.s.unload(); self.tmp.cleanup()
    def event(self,catching_up=False,status='observed'):
        return N(type='mission_accepted',data={'mission_name':'Test delivery'},environment='LIVE',catching_up=catching_up,status=status)
    async def test_off_by_default_and_late_telemetry(self):
        await self.s.on_log(self.event())
        self.assertEqual(self.s.pending,[])
        self.assertEqual(self.telemetry.on.call_count,1)
        self.assertEqual(self.s.model,'local')
        self.assertFalse(self.s.reference_enabled)
    async def test_start_new_events_only_and_dedupe(self):
        await self.s.chronicles_control('start')
        await self.s.on_log(self.event(catching_up=True))
        await self.s.on_log(self.event(status='requested'))
        self.assertEqual(self.s.pending,[])
        await self.s.on_log(self.event())
        await self.s.on_log(self.event())
        self.assertEqual(len(self.s.pending),1)
        self.assertEqual(self.s.last_event,'mission_accepted')
    async def test_status_doesnt_interrupt(self):
        await self.s.chronicles_control('start')
        g=self.s.generation
        status=json.loads(await self.s.chronicles_control('status'))
        self.assertEqual(status['mode'],'running')
        self.assertEqual(self.s.generation,g)
    async def test_hud_failure_does_not_prevent_speech(self):
        await self.s.chronicles_control('start')
        self.hud.show_message.side_effect=RuntimeError('HUD off')
        r=await self.s.output('Test',self.s.generation)
        self.assertTrue(r['voice'])
        self.assertFalse(r['hud'])
        self.assertEqual(r['errors'],['HUD: RuntimeError'])
    async def test_danger_and_generation_block_speech(self):
        await self.s.chronicles_control('start')
        self.s.danger=time.monotonic()+90
        await self.s.output('Test',self.s.generation)
        self.tts.speak.assert_not_called()
    async def test_test_does_not_start_or_record(self):
        r=await self.s.chronicles_test()
        self.assertIn('test, not a game event',r)
        self.assertEqual(self.s.mode,'stopped')
        self.assertEqual(self.s.history,[])
    async def test_stop_clears_pending(self):
        await self.s.chronicles_control('start')
        await self.s.on_log(self.event())
        await self.s.chronicles_control('stop')
        self.assertEqual(self.s.pending,[])
        self.assertFalse(self.s.activity_ready(time.monotonic()))
    async def test_provider_explicit(self):
        status=json.loads(await self.s.chronicles_provider('main',True))
        self.assertEqual(status['model'],'main')
        self.assertFalse(status['reference_lookups'])
    async def test_local_worker(self):
        # Accelerate just the worker's five-second poll while retaining its real logic.
        await self.s.chronicles_control('start')
        await self.s.on_log(self.event())
        for _ in range(60):
            if self.s.completed: break
            await asyncio.sleep(.1)
        self.assertEqual(self.s.completed,1)
        self.s.wingman.local_ai.generate.assert_awaited_once()
        self.s.wingman.ai.generate.assert_not_called()
        self.tts.speak.assert_awaited_once()
        self.assertTrue(self.s.path.exists())

if __name__=='__main__': unittest.main()
