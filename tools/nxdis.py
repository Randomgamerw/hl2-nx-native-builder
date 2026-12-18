import sys, os, struct
sys.path.insert(0, os.path.dirname(__file__))
import nxbin, capstone
img, info = nxbin.load(sys.argv[1]); a=int(sys.argv[2],0); n=int(sys.argv[3]) if len(sys.argv)>3 else 40
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
for i in md.disasm(img[a:a+4*n], a): print('%x: %s %s' % (i.address, i.mnemonic, i.op_str))
