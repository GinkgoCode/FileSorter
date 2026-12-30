import unittest, tempfile, subprocess, sys, json, os, shutil
from pathlib import Path
HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
sys.path.insert(0, str(SRC))
script = SRC / "filesorter.py"
class Tests(unittest.TestCase):
 def setUp(self):
    temp=tempfile.TemporaryDirectory(dir=HERE)
    self.addCleanup(temp.cleanup)
    self.r=Path(temp.name).resolve()/'测试 空格'
    self.r.mkdir()
 def put(self,name,data=b'x'):
    p=self.r/name
    p.parent.mkdir(exist_ok=True,parents=True)
    p.write_bytes(data)
    return p
 def snap(self):
    return {str(p.relative_to(self.r)):p.read_bytes() if p.is_file() else None for p in self.r.rglob('*')}
 def cli(self,*args,code=0,folder=True,exe=script):
    p=subprocess.run([sys.executable,'-B',str(exe)]+([str(self.r)] if folder else [])+list(args),capture_output=True,encoding='utf8',timeout=12)
    self.assertEqual(p.returncode,code,p.stdout+p.stderr)
    self.assertNotIn('Traceback',p.stderr)
    return p.stdout+p.stderr
 def unchanged(self,*args,**kw):
    s=self.snap()
    out=self.cli(*args,**kw)
    self.assertEqual(s,self.snap())
    return out
 def test_help(self):
    for flag in ['--yes','--undo','--dry-run','示例']: self.assertIn(flag,self.cli('--help',folder=False))
 def test_version(self):
    import filesorter
    self.assertEqual(self.unchanged('--version',folder=False).strip(),f'FileSorter v{filesorter.VERSION}')
 def test_args(self):
    for a in [[],[str(self.r/'missing')],[str(script)],[str(self.r),'--yes','--dry-run'],[str(self.r),'--ye']]:
        self.unchanged(*a,folder=False,code=2)
 def test_empty(self):
    self.unchanged('--yes')
    self.unchanged('--undo','--yes')
 def test_skip(self):
    self.put('子目录/a.jpg')
    exe=self.r/script.name
    shutil.copyfile(script,exe)
    self.unchanged('--yes',exe=exe)
 def test_roundtrip(self):
    files={'甲.JpG':'图片','音 乐.MP3':'音频','a.mp4':'视频','b.tar.gz':'压缩包','报表.xlsx':'文档','未知.xyz':'其他','README':'其他'}
    env=self.put('.env',b'keep')
    for n in files:self.put(n,n.encode())
    a=self.unchanged()
    self.assertEqual(a,self.unchanged('--dry-run'))
    b=self.cli('--yes')
    self.assertNotIn('.env',a)
    self.assertEqual(env.read_bytes(),b'keep')
    self.assertEqual(a.splitlines()[1:-1],b.splitlines()[2:-1])
    for n,g in files.items():self.assertEqual((self.r/g/n).read_bytes(),n.encode())
    self.unchanged('--yes')
    self.unchanged('--undo')
    self.cli('--undo','--yes')
    for n in files:self.assertEqual((self.r/n).read_bytes(),n.encode())
    self.unchanged('--undo','--yes')
 def test_numbering(self):
    for n in ['图片/A.jpg','图片/a (1).jpg','a.jpg','a (2).jpg']:self.put(n,n.encode())
    self.cli('--yes')
    self.assertEqual((self.r/'图片/a (3).jpg').read_bytes(),b'a.jpg')
    self.cli('--undo','--yes')
    for n in ['图片/A.jpg','图片/a (1).jpg','a.jpg','a (2).jpg']:self.assertEqual((self.r/n).read_bytes(),n.encode())
 def test_category_block(self):
    self.put('图片');self.put('a.jpg')
    self.unchanged('--yes',code=2)
 def test_attributes(self):
    import ctypes,stat
    for n,flag in [('隐私.txt',stat.FILE_ATTRIBUTE_HIDDEN),('系统.jpg',stat.FILE_ATTRIBUTE_SYSTEM)]:
        p=self.put(n)
        self.assertTrue(ctypes.windll.kernel32.SetFileAttributesW(str(p),flag))
        self.assertTrue(p.stat().st_file_attributes & flag)
    self.assertIn('共 0',self.unchanged('--dry-run'))
    self.unchanged('--yes')
 def test_protected_tree(self):
    from unittest.mock import patch
    self.put('a.txt')
    with patch.dict(os.environ,{'ProgramData':str(self.r.parent)}):
        for flags in [[],['--yes'],['--undo','--yes']]:
            self.assertIn('受保护',self.unchanged(*flags,code=2))
    with patch.dict(os.environ,{'ProgramData':str(self.r.parent/'测试')}):
        self.assertIn('a.txt',self.unchanged())
 def test_protected_roots(self):
    import filesorter
    for path in [Path(self.r.anchor),Path.home(),Path(os.environ['SystemRoot']),Path(os.environ['SystemRoot'])/'System32']:
        with self.assertRaises(ValueError):
            filesorter.check_folder(path)
 def test_protected_after_sort(self):
    import ctypes,stat
    self.batch()
    self.assertTrue(ctypes.windll.kernel32.SetFileAttributesW(str(self.r/'图片/b.jpg'),stat.FILE_ATTRIBUTE_HIDDEN))
    self.assertIn('受保护',self.unchanged('--undo','--yes',code=2))
 def test_history_block(self):
    self.put('.filesorter');self.put('a.jpg')
    self.unchanged('--yes',code=2)
 def batch(self):
    self.put('a.pdf');self.put('b.jpg')
    self.cli('--yes')
 def test_conflict(self):
    self.batch();self.put('b.jpg',b'new');self.unchanged('--undo','--yes',code=2)
 def test_changed(self):
    self.batch();self.put('图片/b.jpg',b'changed');self.unchanged('--undo','--yes',code=2)
 def test_missing(self):
    self.batch();(self.r/'图片/b.jpg').rename(self.r/'other');self.unchanged('--undo','--yes',code=2)
 def test_replaced(self):
    self.batch();p=self.r/'图片/b.jpg';p.rename(self.r/'other');self.put('图片/b.jpg');self.unchanged('--undo','--yes',code=2)
 def test_log(self):
    self.batch();p=next((self.r/'.filesorter').glob('*.json'));data=json.loads(p.read_text(encoding='utf8'))
    for bad in ['{','{}','{"version":1,"files":[1]}']:
        p.write_text(bad);self.unchanged('--undo','--yes',code=2)
    data['files'][1][0]='../outside'
    p.write_text(json.dumps(data));self.unchanged('--undo','--yes',code=2)
 def test_latest(self):
    self.batch();self.put('c.zip');self.cli('--yes');self.cli('--undo','--yes')
    self.assertTrue((self.r/'c.zip').exists() and (self.r/'图片/b.jpg').exists())
    self.unchanged('--undo','--yes')
 def test_partial(self):
    a=self.put('a.pdf');b=self.put('b.jpg')
    with b.open('rb'):self.assertIn('已移动 1',self.cli('--yes',code=1))
    self.cli('--undo','--yes');self.assertTrue(a.exists() and b.exists())
 def test_partial_undo(self):
    self.batch()
    with (self.r/'图片/b.jpg').open('rb'):self.assertIn('已移动 1',self.cli('--undo','--yes',code=1))
    self.cli('--undo','--yes');self.assertTrue((self.r/'a.pdf').exists() and (self.r/'b.jpg').exists())
 def test_failed_batch_history(self):
    self.batch()
    with self.put('c.txt').open('rb'):self.assertIn('已移动 0',self.cli('--yes',code=1))
    print(self.cli('--undo','--yes'))
    self.assertTrue((self.r/'a.pdf').exists() and (self.r/'b.jpg').exists())
 def test_same_metadata(self):
    self.batch();p=self.r/'图片/b.jpg';s=p.stat();p.write_bytes(b'y');os.utime(p,ns=(s.st_atime_ns,s.st_mtime_ns))
    self.unchanged('--undo','--yes',code=2)
 def test_bulk(self):
    for i in range(120):self.put(str(i)+'.txt',bytes([i]))
    self.cli('--yes');self.cli('--undo','--yes')
    for i in range(120):self.assertEqual((self.r/(str(i)+'.txt')).read_bytes(),bytes([i]))

class Extra(Tests):
 def log(self):
    f=next((self.r/'.filesorter').glob('*.json'))
    return f,json.loads(f.read_text(encoding='utf8'))
 def test_legacy(self):
    self.batch()
    f,d=self.log();d['version']=1
    for e in d['files']:e[2].pop()
    f.write_text(json.dumps(d))
    self.assertIn('旧版记录',self.cli('--undo','--yes'))
    self.assertTrue((self.r/'a.pdf').exists() and (self.r/'b.jpg').exists())
 def test_duplicate(self):
    self.batch()
    f,d=self.log();d['files'].append(d['files'][0])
    f.write_text(json.dumps(d));self.unchanged('--undo','--yes',code=2)
 def test_large(self):
    data=b'a'*(3*1024*1024)
    self.put('large.zip',data);self.cli('--yes')
    p=self.r/'压缩包/large.zip';s=p.stat()
    p.write_bytes(data[:-1]+b'b');os.utime(p,ns=(s.st_atime_ns,s.st_mtime_ns))
    self.unchanged('--undo','--yes',code=2)
 def test_unmoved(self):
    a=self.put('a.pdf');b=self.put('b.jpg')
    with b.open('rb'):self.assertIn('--undo --dry-run',self.cli('--yes',code=1))
    b.write_bytes(b'edited')
    self.cli('--undo','--yes')
    self.assertEqual(a.read_bytes(),b'x');self.assertEqual(b.read_bytes(),b'edited')
del Tests
unittest.main(verbosity=2)
