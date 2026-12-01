import pyarrow.parquet as pq, pyarrow as pa, sys, glob, os
for f in glob.glob(sys.argv[1]+'/*.parquet'):
    t = pq.read_table(f)
    with pa.OSFile(f[:-8]+'.arrow','wb') as s, pa.ipc.new_stream(s, t.schema, options=pa.ipc.IpcWriteOptions(compression=None)) as w: w.write_table(t)
    print(os.path.basename(f), os.path.getsize(f), os.path.getsize(f[:-8]+'.arrow'))
