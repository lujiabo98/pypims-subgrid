"""Public interface, provenance, reconstruction and budget failure tests.
公开接口、来源、重构与质量账本失败路径测试。
"""
import csv
import io
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock
import numpy as np
import pandas as pd
from pypims import flood
from pypims import postprocess
from pypims.carlisle import digest, mass_budget, run_case
from pypims.postprocess import initial_depth,metric,_observation_window
from pypims.cli import main as cli_main


class PublicContracts(unittest.TestCase):
    def test_cpu_request_does_not_import_cuda(self):
        native=types.SimpleNamespace(__version__=flood.__version__,run_cpu=lambda case,n:(case,n))
        with mock.patch.object(flood.importlib,'import_module',return_value=native) as load:
            self.assertEqual(flood.run_cpu('/new',3),('/new',3))
            load.assert_called_once_with('pypims._flood_cpu')

    def test_mismatch_rejected(self):
        with mock.patch.object(flood.importlib,'import_module',return_value=types.SimpleNamespace(__version__='wrong')):
            with self.assertRaisesRegex(RuntimeError,'mismatch'):
                flood.run('/new')

    def test_missing_cuda_is_explicit(self):
        error=ModuleNotFoundError("missing",name='pypims_subgrid_cuda')
        with mock.patch.object(flood.importlib,'import_module',side_effect=error):
            with self.assertRaisesRegex(RuntimeError,'cuda12'):
                flood.run_mgpus('/new')

    def test_loader_failure_is_reported_by_info(self):
        with mock.patch.object(flood.importlib,'import_module',side_effect=ImportError('runtime DLL unavailable')):
            result=flood.backend_info('cuda')
        self.assertFalse(result['available'])
        self.assertIn('runtime DLL unavailable',result['error'])

    def test_info_json_on_ascii_redirect(self):
        buffer=io.BytesIO();stream=io.TextIOWrapper(buffer,encoding='ascii')
        with mock.patch.object(flood,'backend_info',return_value=dict(available=False,error='缺少后端')):
            with mock.patch.object(sys,'argv',['pypims-subgrid','info']),mock.patch.object(sys,'stdout',stream):
                cli_main();stream.flush()
        self.assertIn('缺少后端',json.loads(buffer.getvalue().decode('ascii'))['cpu']['error'])

    def test_case_argument_rejections_before_files(self):
        for kwargs in [dict(backend='cpu',devices=[0]),dict(backend='gpu',threads=1),
                       dict(backend='gpu',devices=[0,1]),dict(backend='mgpu',devices=[0,0]),
                       dict(backend='cpu',threads=-1),dict(duration=901)]:
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                run_case('/missing','/missing',25,'/never-created',**kwargs)

    def test_initial_seed_volume(self):
        z=np.array([[0.,1.],[2.,3.]])
        result=initial_depth(z,np.array([[.5]]),2)
        self.assertAlmostEqual(float(result.sum()),2.,places=12)
        np.testing.assert_allclose(result,np.array([[1.5,.5],[0.,0.]]),atol=1e-12)

    def test_missing_frozen_input_rejected_before_case_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'bundle/Coarse_25m/input';source.mkdir(parents=True)
            present=source/'present.dat';present.write_bytes(b'frozen')
            manifest=root/'manifest.json';manifest.write_text(json.dumps(dict(files=[
                dict(path='Coarse_25m/input/present.dat',sha256=digest(present)),
                dict(path='Coarse_25m/input/missing.dat',sha256='0'*64)])))
            with self.assertRaisesRegex(ValueError,'file set differs'):
                run_case(root/'bundle',manifest,25,root/'new-case',prepare_only=True)
            self.assertFalse((root/'new-case').exists())

    def test_metric_bias_and_nodata(self):
        ref=np.array([1.,0.,np.nan]);pred=np.array([.5,.1,9.])
        result=metric(ref,pred,np.array([True,True,True]))
        self.assertEqual(result['cells'],2);self.assertEqual(result['bias_sg_minus_hf_m'],-.5)
        self.assertEqual(result['csi'],.5)

    @staticmethod
    def _complete_run_rows(residual=0.):
        """Only index metadata; no solver or raster files. / 仅构造索引元数据，不调用求解器或读取栅格。"""
        return [dict(dx=dx,case='/not-read',exit_code=0,time_s=245700,
                     relative_mass_residual=residual,mass_residual_m3=0.,
                     boundary_in_m3=1.,rain_m3=0.,clipping_m3=0.)
                for dx in (25,50,100,200)]

    def test_postprocess_rejects_nonfinite_mass_residual(self):
        for residual in (float('nan'),float('inf'),-float('inf')):
            with self.subTest(residual=residual):
                with mock.patch.object(Path,'read_text',return_value=json.dumps(self._complete_run_rows(residual))):
                    with mock.patch.object(postprocess,'_reference') as reference:
                        with self.assertRaisesRegex(ValueError,'mass gate'):
                            postprocess.evaluate('/index.json','/reference.json','/not-created')
                        reference.assert_not_called()

    def test_postprocess_rejects_negative_mass_residual(self):
        with mock.patch.object(Path,'read_text',return_value=json.dumps(self._complete_run_rows(-1.))):
            with mock.patch.object(postprocess,'_reference') as reference:
                with self.assertRaisesRegex(ValueError,'mass gate'):
                    postprocess.evaluate('/index.json','/reference.json','/not-created')
                reference.assert_not_called()

    def test_postprocess_accepts_mass_gate_boundaries(self):
        class ReachedReference(Exception):
            pass
        for residual in (0.,1e-4):
            with self.subTest(residual=residual):
                with mock.patch.object(Path,'read_text',return_value=json.dumps(self._complete_run_rows(residual))):
                    with mock.patch.object(postprocess,'_reference',side_effect=ReachedReference):
                        with self.assertRaises(ReachedReference):
                            postprocess.evaluate('/index.json','/reference.json','/not-created')

    def test_postprocess_rejects_shifted_or_duplicate_hf_times(self):
        times=list(range(0,245701,900))
        for bad_times in ([t+.5 for t in times],times+[245700],times[:-1]+[244800]):
            with self.subTest(last_times=bad_times[-2:],count=len(bad_times)):
                ref=dict(hf_frames=[dict(time_s=t) for t in bad_times])
                file=mock.Mock(side_effect=AssertionError('Invalid frame must not be read'))
                with mock.patch.object(Path,'read_text',return_value=json.dumps(self._complete_run_rows())):
                    with mock.patch.object(postprocess,'_reference',return_value=(ref,file)):
                        with self.assertRaisesRegex(ValueError,'frozen 274 frames'):
                            postprocess.evaluate('/index.json','/reference.json','/not-created')
                        file.assert_not_called()

    def test_postprocess_accepts_exact_hf_times_including_both_endpoints(self):
        class ReachedRaster(Exception):
            pass
        for floating in (False,True):
            times=list(range(0,245701,900))
            if floating:
                times=[float(t) for t in times]
            ref=dict(hf_frames=[dict(time_s=t,path='/not-read') for t in reversed(times)],
                     dem=dict(path='/not-read-dem'))
            with self.subTest(floating=floating):
                with mock.patch.object(Path,'read_text',return_value=json.dumps(self._complete_run_rows())):
                    with mock.patch.object(postprocess,'_reference',return_value=(ref,lambda row:Path(row['path']))):
                        with mock.patch.object(postprocess,'raster',side_effect=ReachedRaster):
                            with self.assertRaises(ReachedRaster):
                                postprocess.evaluate('/index.json','/reference.json','/not-created')

    def test_observation_physical_endpoints_do_not_depend_on_pandas_scaling(self):
        data=pd.DataFrame(dict(dateTime=[
            '2005-01-07T00:14:59.999999999','2005-01-07T00:15:00',
            '2005-01-09T20:15:00','2005-01-09T20:15:00.000000001',
            'NaT','2005-01-07T01:00:00','2005-01-07T02:00:00'],
            value=[2.,3.,4.,5.,6.,7.,np.nan],quality=['Good']*5+['Bad','Good']))
        seconds,levels=_observation_window(data,'2005-01-07 00:00:00',6.934)
        np.testing.assert_array_equal(seconds,np.array([900.,245700.]))
        np.testing.assert_allclose(levels,np.array([9.934,10.934]),rtol=0,atol=2e-15)
        legacy_endpoint=np.float64(245700000000000)*np.float64(1e-9)
        self.assertGreater(legacy_endpoint,245700.)

    def test_ledger_mass_and_negative_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            case=Path(tmp);(case/'output').mkdir();p=case/'output/mass_balance.csv'
            row=dict(time_s=100,volume_m3=64,boundary_in_m3=0,boundary_out_m3=0,rain_m3=64,
                     infiltration_m3=0,sewer_m3=0,clipping_m3=0,min_h_after_advection_m=0,
                     cells_negative_volume=0,cumulative_balance_residual_m3=0)
            def save():
                with p.open('w',newline='') as f:
                    w=csv.DictWriter(f,fieldnames=list(row));w.writeheader();w.writerow(row)
            save();self.assertTrue(mass_budget(case,100)['passed'])
            row['cells_negative_volume']=1;save()
            with self.assertRaisesRegex(RuntimeError,'Negative-volume'):
                mass_budget(case,100)
            row['cells_negative_volume']=0;row['time_s']=99;save()
            with self.assertRaisesRegex(RuntimeError,'Incomplete'):
                mass_budget(case,100)


if __name__=='__main__':
    unittest.main()
