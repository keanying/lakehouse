package finsql;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.flink.table.api.EnvironmentSettings;
import org.apache.flink.table.api.TableEnvironment;
import org.apache.flink.table.planner.factories.TestValuesTableFactory;
import org.apache.flink.types.Row;

import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.time.LocalDateTime;
import java.util.*;

/** 用 values 连接器模拟 binlog 源表、业务库 / 维表查找表和服务表，流模式真跑作业 SQL，最终服务表内容按 JSON 打印。 */
public class RunJob {
    public static void main(String[] a) throws Exception {
        String job = new String(Files.readAllBytes(Paths.get(a[0])), "UTF-8");
        JsonNode fx = new ObjectMapper().readTree(new String(Files.readAllBytes(Paths.get(a[1])), "UTF-8"));
        TableEnvironment te = TableEnvironment.create(EnvironmentSettings.inStreamingMode());
        Set<String> dbs = new HashSet<>();
        Iterator<Map.Entry<String, JsonNode>> it = fx.get("tables").fields();
        while (it.hasNext()) {
            Map.Entry<String, JsonNode> e = it.next();
            String name = e.getKey();
            JsonNode t = e.getValue();
            String db = name.split("\\.")[0];
            if (dbs.add(db)) te.executeSql("CREATE DATABASE IF NOT EXISTS " + db);
            List<String> types = new ArrayList<>();
            StringBuilder cols = new StringBuilder();
            for (JsonNode c : t.get("cols")) {
                if (cols.length() > 0) cols.append(", ");
                cols.append(c.get(0).asText()).append(' ').append(c.get(1).asText());
                types.add(c.get(1).asText());
            }
            List<Row> rows = new ArrayList<>();
            for (JsonNode r : t.get("rows")) {
                Object[] v = new Object[types.size()];
                for (int i = 0; i < v.length; i++) v[i] = conv(r.get(i), types.get(i));
                rows.add(Row.of(v));
            }
            String id = TestValuesTableFactory.registerData(rows);
            boolean proc = t.has("proc") && t.get("proc").asBoolean();
            te.executeSql("CREATE TABLE " + name + " (" + cols + (proc ? ", proc_time AS PROCTIME()" : "")
                    + ") WITH ('connector'='values', 'data-id'='" + id + "')");
        }
        JsonNode sk = fx.get("sink");
        StringBuilder cols = new StringBuilder();
        for (JsonNode c : sk.get("cols")) cols.append(c.get(0).asText()).append(' ').append(c.get(1).asText()).append(", ");
        List<String> pk = new ArrayList<>();
        for (JsonNode c : sk.get("pk")) pk.add(c.asText());
        String sdb = sk.get("name").asText().split("\\.")[0];
        if (dbs.add(sdb)) te.executeSql("CREATE DATABASE IF NOT EXISTS " + sdb);
        te.executeSql("CREATE TABLE " + sk.get("name").asText() + " (" + cols + "PRIMARY KEY (" + String.join(", ", pk)
                + ") NOT ENFORCED) WITH ('connector'='values', 'sink-insert-only'='false')");

        // 作业 SQL：去掉注释与 JDBC 专用的 OPTIONS 提示（values 连接器不认），逐条执行
        String sql = job.replaceAll("(?m)--[^\\n]*$", "").replaceAll("/\\*\\+\\s*OPTIONS\\([^)]*\\)\\s*\\*/", "");
        for (String st : sql.split(";\\s*(\\n|$)")) {
            if (st.trim().isEmpty()) continue;
            java.util.regex.Matcher m = java.util.regex.Pattern.compile("(?is)\\s*SET\\s+'([^']+)'\\s*=\\s*'([^']*)'\\s*").matcher(st);
            if (m.matches()) {   // SET 是 SQL 客户端命令，TableEnvironment 不认：转成作业配置
                te.getConfig().getConfiguration().setString(m.group(1), m.group(2));
                continue;
            }
            try {
                if (st.trim().toUpperCase().startsWith("INSERT") && System.getenv("EXPLAIN_OUT") != null)   // 调试：另存执行计划（数查找关联个数、看子计划复用）
                    Files.write(Paths.get(System.getenv("EXPLAIN_OUT")), te.explainSql(st).getBytes("UTF-8"));
                if (st.trim().toUpperCase().startsWith("INSERT")) te.executeSql(st).await();
                else te.executeSql(st);
            } catch (Exception e) {   // 报出是哪一条语句出错，再抛出
                Throwable c = e;
                while (c.getCause() != null) c = c.getCause();
                System.err.println("FAILED AT: " + st.trim().substring(0, Math.min(120, st.trim().length())) + "\nERROR: " + e.getMessage() + "\nROOT: " + c);
                System.exit(2);
            }
        }
        // 调试：其余参数是查询语句，逐条打印变更流（+I / -U / +U / -D），用于定位中间视图
        for (int i = 3; i < a.length; i++) {
            System.out.println("== " + a[i]);
            try (org.apache.flink.util.CloseableIterator<Row> it2 = te.executeSql(a[i]).collect()) {
                while (it2.hasNext()) System.out.println(it2.next());
            } catch (Exception e) {
                System.out.println("ERROR " + String.valueOf(e.getMessage()).split("\n")[0]);
            }
        }
        String sinkTable = sk.get("name").asText().split("\\.")[1];
        ObjectMapper om = new ObjectMapper();
        List<List<String>> out = new ArrayList<>();
        for (Row r : TestValuesTableFactory.getResults(sinkTable)) {
            List<String> v = new ArrayList<>();
            for (int i = 0; i < r.getArity(); i++) v.add(r.getField(i) == null ? null : String.valueOf(r.getField(i)));
            out.add(v);
        }
        Files.write(Paths.get(a[2]), om.writeValueAsBytes(out));
        System.out.println("rows " + out.size());
    }

    static Object conv(JsonNode n, String type) {
        if (n == null || n.isNull()) return null;
        String t = type.toUpperCase();
        if (t.startsWith("BIGINT")) return n.asLong();
        if (t.startsWith("INT")) return n.asInt();
        if (t.startsWith("DECIMAL")) return new BigDecimal(n.asText());
        if (t.startsWith("TIMESTAMP")) return LocalDateTime.parse(n.asText().replace(' ', 'T'));
        return n.asText();
    }
}
