SELECT json_agg(r ORDER BY r.name)::text FROM (
  SELECT c.relname AS name, CASE c.relkind WHEN 'v' THEN 'View' ELSE 'Table' END AS kind,
    (SELECT json_agg(json_build_object(
        'name',a.attname,'type',format_type(a.atttypid,a.atttypmod),
        'nullable',NOT a.attnotnull,
        'primary',EXISTS(SELECT FROM pg_constraint k WHERE k.conrelid=c.oid AND k.contype='p' AND a.attnum=ANY(k.conkey)),
        'target',(SELECT f.relname||'.'||b.attname FROM pg_constraint k
          JOIN pg_class f ON f.oid=k.confrelid
          JOIN pg_attribute b ON b.attrelid=f.oid AND b.attnum=k.confkey[1]
          WHERE k.conrelid=c.oid AND k.contype='f' AND k.conkey[1]=a.attnum LIMIT 1)
    ) ORDER BY a.attnum) FROM pg_attribute a
    WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped) AS columns
  FROM pg_class c WHERE c.relnamespace='public'::regnamespace AND c.relkind IN ('r','v')
) r;
