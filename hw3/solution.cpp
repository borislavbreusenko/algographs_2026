#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <deque>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <optional>
#include <queue>
#include <regex>
#include <sstream>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <vector>

struct Edge {
    int to;
    size_t rev;
    int64_t residual;
};

using Graph = std::vector<std::vector<Edge>>;

Graph ReadData(std::istream& input, int n, int m) {
    Graph graph(n);
    std::vector<std::unordered_map<int, size_t>> indices(n);

    for (int i = 0; i < m; i++) {
        int u, v;
        int64_t capacity;
        if (!(input >> u >> v >> capacity)) {
            throw std::runtime_error("Failed to read an edge");
        }
        if (u < 0 || u >= n || v < 0 || v >= n || u == v ||
            capacity < 1 || capacity > 1000000) {
            throw std::runtime_error("Invalid edge");
        }

        auto found = indices[u].find(v);
        if (found != indices[u].end()) {
            graph[u][found->second].residual += capacity;
            continue;
        }

        size_t forward_index = graph[u].size();
        size_t reverse_index = graph[v].size();
        graph[u].push_back({v, reverse_index, capacity});
        graph[v].push_back({u, forward_index, 0});
        indices[u].emplace(v, forward_index);
        indices[v].emplace(u, reverse_index);
    }
    return graph;
}

struct Result {
    int64_t max_flow;
    int64_t pushes;
    int64_t relabels;
    int64_t global_relabels;
};

struct TimeLimitReached {};

class PushRelabel {
private:
    Graph& graph;
    int source;
    int sink;
    bool use_global;
    bool use_highest;
    std::chrono::steady_clock::time_point started = std::chrono::steady_clock::now();
    double time_limit;
    int time_checks_left = 1;
    std::vector<int> height;
    std::vector<int64_t> excess;
    std::vector<size_t> current;
    std::queue<int> active;
    std::vector<std::deque<int>> buckets;
    int highest_active = -1;
    std::vector<bool> in_queue;
    int64_t pushes = 0;
    int64_t relabels = 0;
    int64_t global_relabels = 0;
    int64_t last_global_operation = 0;

    void CheckTimeLimit(bool force = false) {
        // Проверяем часы раз в 1024 вызова, чтобы не измерять время на каждой дуге.
        if (!force && --time_checks_left > 0) {
            return;
        }
        time_checks_left = 1024;
        if (std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count()
            >= time_limit) {
            throw TimeLimitReached{};
        }
    }

    void Activate(int node) {
        if (node != source && node != sink && excess[node] > 0 &&
            height[node] < static_cast<int>(graph.size()) && !in_queue[node]) {
            if (use_highest) {
                buckets[height[node]].push_back(node);
                highest_active = std::max(highest_active, height[node]);
            } else {
                active.push(node);
            }
            in_queue[node] = true;
        }
    }

    int TakeActive() {
        int node;
        if (use_highest) {
            while (highest_active >= 0 && buckets[highest_active].empty()) {
                highest_active--;
            }
            if (highest_active < 0) {
                return -1;
            }
            node = buckets[highest_active].front();
            buckets[highest_active].pop_front();
        } else {
            if (active.empty()) {
                return -1;
            }
            node = active.front();
            active.pop();
        }
        in_queue[node] = false;
        return node;
    }

    void GlobalRelabel() {
        int n = static_cast<int>(graph.size());
        std::fill(height.begin(), height.end(), n);
        height[sink] = 0;
        std::queue<int> queue;
        queue.push(sink);

        while (!queue.empty()) {
            int node = queue.front();
            queue.pop();
            for (const auto& edge : graph[node]) {
                CheckTimeLimit();
                // BFS идёт против направления доступных остаточных дуг.
                const auto& reverse = graph[edge.to][edge.rev];
                if (edge.to != source && height[edge.to] == n && reverse.residual > 0) {
                    height[edge.to] = height[node] + 1;
                    queue.push(edge.to);
                }
            }
        }

        std::fill(current.begin(), current.end(), 0);
        std::fill(in_queue.begin(), in_queue.end(), false);
        active = {};
        for (auto& bucket : buckets) {
            CheckTimeLimit();
            bucket.clear();
        }
        highest_active = -1;
        for (int node = 0; node < n; node++) {
            CheckTimeLimit();
            Activate(node);
        }
        global_relabels++;
        last_global_operation = pushes + relabels;
    }

    void Push(int node, size_t edge_index) {
        auto& edge = graph[node][edge_index];
        int64_t amount = std::min(excess[node], edge.residual);
        edge.residual -= amount;
        graph[edge.to][edge.rev].residual += amount;
        excess[node] -= amount;
        excess[edge.to] += amount;
        pushes++;
        Activate(edge.to);
    }

    void Relabel(int node) {
        int new_height = std::numeric_limits<int>::max();
        for (const auto& edge : graph[node]) {
            CheckTimeLimit();
            if (edge.residual > 0) {
                new_height = std::min(new_height, height[edge.to] + 1);
            }
        }
        height[node] = new_height;
        current[node] = 0;
        relabels++;
    }

    bool Discharge(int node) {
        while (excess[node] > 0 && height[node] < static_cast<int>(graph.size())) {
            CheckTimeLimit();
            if (current[node] == graph[node].size()) {
                Relabel(node);
            } else {
                const auto& edge = graph[node][current[node]];
                if (edge.residual > 0 && height[node] == height[edge.to] + 1) {
                    Push(node, current[node]);
                } else {
                    current[node]++;
                    continue;
                }
            }

            if (use_global && pushes + relabels - last_global_operation ==
                                  static_cast<int64_t>(graph.size())) {
                // Run выполнит BFS и заново поставит активные вершины в очередь.
                return true;
            }
        }
        return false;
    }

public:
    PushRelabel(Graph& input_graph, int source_node, int sink_node,
                bool global_relabel = false, bool highest_label = false,
                double time_limit_seconds = 60)
        : graph(input_graph), source(source_node), sink(sink_node),
          use_global(global_relabel), use_highest(highest_label),
          time_limit(time_limit_seconds),
          height(graph.size(), 0), excess(graph.size(), 0),
          current(graph.size(), 0), buckets(use_highest ? graph.size() : 0),
          in_queue(graph.size(), false) {
    }

    Result Run() {
        CheckTimeLimit(true);
        height[source] = static_cast<int>(graph.size());

        for (auto& edge : graph[source]) {
            CheckTimeLimit();
            int64_t amount = edge.residual;
            if (amount == 0) {
                continue;
            }
            edge.residual = 0;
            graph[edge.to][edge.rev].residual += amount;
            excess[source] -= amount;
            excess[edge.to] += amount;
            pushes++;
            Activate(edge.to);
        }

        while (true) {
            int node = TakeActive();
            if (node == -1) {
                break;
            }
            if (Discharge(node)) {
                GlobalRelabel();
            }
        }
        CheckTimeLimit(true);
        return {excess[sink], pushes, relabels, global_relabels};
    }
};

void PrintStats(const Result& result, double elapsed_ms) {
    std::cerr << "pushes=" << result.pushes << "\n";
    std::cerr << "relabels=" << result.relabels << "\n";
    std::cerr << "global_relabels=" << result.global_relabels << "\n";
    std::cerr << "time_ms=" << std::fixed << std::setprecision(6) << elapsed_ms << "\n";
}

namespace fs = std::filesystem;

struct Options {
    std::string version = "baseline";
    bool run_tests = false;
    bool show_stats = false;
    int generate_n = 0;
    double time_limit = 60;
    fs::path tests_dir = "tests";
    fs::path report_dir = "report";
};

void ReadHeader(std::istream& input, int& n, int& m, int& source, int& sink) {
    if (!(input >> n >> m >> source >> sink)) {
        throw std::runtime_error("Failed to read V E s t");
    }
    if (n < 2 || m < 0 || source < 0 || source >= n ||
        sink < 0 || sink >= n || source == sink) {
        throw std::runtime_error("Invalid V E s t");
    }
}

struct TimedResult {
    Result stats;
    double time_ms;
};

TimedResult Solve(Graph& graph, int source, int sink, const Options& options) {
    auto start = std::chrono::steady_clock::now();
    PushRelabel solver(graph, source, sink,
                       options.version == "gr" || options.version == "optimized",
                       options.version == "hl" || options.version == "optimized",
                       options.time_limit);
    auto result = solver.Run();
    double elapsed = std::chrono::duration<double, std::milli>(
        std::chrono::steady_clock::now() - start).count();
    return {result, elapsed};
}

void GenerateGraph(int n) {
    if (n < 4) {
        throw std::runtime_error("Generation requires at least 4 vertices");
    }
    int k = (n - 2) / 2;
    int dense = n - 2 - k;
    int64_t m = 2LL * k + 1 + 1LL * dense * dense;
    if (m > std::numeric_limits<int>::max()) {
        throw std::runtime_error("Generated graph has too many edges");
    }
    int sink = n - 1;
    std::cout << n << ' ' << m << " 0 " << sink << '\n';
    for (int node = 1; node <= k; node++) {
        std::cout << "0 " << node << " 1\n";
    }
    std::cout << "0 " << k + 1 << " 1\n";
    // Дуги в сток стоят перед внутренними дугами плотного блока.
    for (int node = 1; node < sink; node++) {
        std::cout << node << ' ' << sink << " 1\n";
    }
    for (int u = k + 1; u < sink; u++) {
        for (int v = k + 1; v < sink; v++) {
            if (u != v) {
                std::cout << u << ' ' << v << " 1\n";
            }
        }
    }
    if (!std::cout) {
        throw std::runtime_error("Failed to write generated graph");
    }
}

std::unordered_map<std::string, int64_t> ReadAnswers(const fs::path& tests_dir) {
    std::unordered_map<std::string, int64_t> answers;
    // Формат answers.json в задании: массив плоских объектов с path и max_flow.
    std::regex object_pattern(R"(\{[^{}]*\})");
    std::regex path_pattern(R"json("path"\s*:\s*"([^"\\]+)")json");
    std::regex flow_pattern(R"("max_flow"\s*:\s*([0-9]+))");
    for (const auto& entry : fs::recursive_directory_iterator(tests_dir)) {
        if (!entry.is_regular_file() || entry.path().filename() != "answers.json") {
            continue;
        }
        std::ifstream input(entry.path());
        if (!input) {
            throw std::runtime_error("Cannot read " + entry.path().string());
        }
        std::string data((std::istreambuf_iterator<char>(input)), {});
        size_t count = 0;
        for (auto it = std::sregex_iterator(data.begin(), data.end(), object_pattern);
             it != std::sregex_iterator(); ++it) {
            std::string object = it->str();
            std::smatch path_match, flow_match;
            if (!std::regex_search(object, path_match, path_pattern) ||
                !std::regex_search(object, flow_match, flow_pattern)) {
                throw std::runtime_error("Invalid answer entry in " + entry.path().string());
            }
            fs::path graph_path = entry.path().parent_path() / path_match[1].str();
            auto key = fs::relative(graph_path, tests_dir).generic_string();
            if (!fs::is_regular_file(graph_path) ||
                !answers.emplace(key, std::stoll(flow_match[1].str())).second) {
                throw std::runtime_error("Missing graph or duplicate answer: " + key);
            }
            count++;
        }
        if (count == 0) {
            throw std::runtime_error("No answers in " + entry.path().string());
        }
    }
    return answers;
}

std::string CsvCell(const std::string& value) {
    std::string result = "\"";
    for (char c : value) {
        if (c == '"') {
            result += '"';
        }
        result += c;
    }
    return result + '"';
}

int RunTests(const Options& options) {
    auto answers = ReadAnswers(options.tests_dir);
    std::vector<fs::path> paths;
    for (const auto& entry : fs::recursive_directory_iterator(options.tests_dir)) {
        if (entry.is_regular_file() && entry.path().extension() == ".txt") {
            paths.push_back(entry.path());
        }
    }
    std::sort(paths.begin(), paths.end());
    if (paths.empty()) {
        throw std::runtime_error("No graph files in " + options.tests_dir.string());
    }
    fs::create_directories(options.report_dir);
    std::ofstream table(options.report_dir / (options.version + ".csv"));
    std::ofstream log(options.report_dir / ("run_" + options.version + ".txt"));
    if (!table || !log) {
        throw std::runtime_error("Cannot write reports");
    }
    table.exceptions(std::ios::badbit | std::ios::failbit);
    log.exceptions(std::ios::badbit | std::ios::failbit);
    table << "path,family,n,m,version,status,expected,max_flow,pushes,relabels,"
             "global_relabels,time_ms,time_limit_ms,message\n";
    table << std::fixed << std::setprecision(6);
    log << "version=" << options.version << "\ntests=" << fs::absolute(options.tests_dir)
        << "\ntime_limit_seconds=" << options.time_limit
        << "\nTime excludes graph reading; initial pushes are counted.\n";
    int passed = 0, failed = 0, timeouts = 0;
    for (const auto& path : paths) {
        std::string key = fs::relative(path, options.tests_dir).generic_string();
        std::string family = fs::path(key).parent_path().generic_string();
        if (family.empty()) {
            family = fs::canonical(options.tests_dir).filename().string();
        }
        auto expected = answers.find(key);
        int n = 0, m = 0, source = 0, sink = 0;
        std::optional<TimedResult> result;
        std::string status, message;
        try {
            std::ifstream input(path);
            ReadHeader(input, n, m, source, sink);
            auto graph = ReadData(input, n, m);
            result = Solve(graph, source, sink, options);
            const auto& stats = result->stats;
            int64_t expected_globals = 0;
            if (options.version == "gr" || options.version == "optimized") {
                expected_globals = (stats.pushes + stats.relabels) / n;
            }
            if (stats.global_relabels != expected_globals) {
                throw std::runtime_error("Invalid Global relabel frequency");
            }
            if (expected == answers.end()) {
                status = "missing_answer";
                message = "No expected flow in answers.json";
            } else {
                status = stats.max_flow == expected->second ? "pass" : "wrong_answer";
            }
        } catch (const TimeLimitReached&) {
            status = "timeout";
            message = "Algorithm exceeded its time limit";
        } catch (const std::exception& error) {
            status = "error";
            message = error.what();
        }
        passed += status == "pass";
        timeouts += status == "timeout";
        failed += status != "pass" && status != "timeout";
        table << CsvCell(key) << ',' << CsvCell(family) << ',' << n << ',' << m << ','
              << CsvCell(options.version) << ',' << CsvCell(status) << ',';
        if (expected != answers.end()) {
            table << expected->second;
        }
        table << ',';
        if (result) {
            const auto& stats = result->stats;
            table << stats.max_flow << ',' << stats.pushes << ',' << stats.relabels << ','
                  << stats.global_relabels << ',' << result->time_ms;
        } else {
            table << ",,,,";
        }
        table << ',' << options.time_limit * 1000 << ',' << CsvCell(message) << '\n';
        table.flush();
        std::ostringstream line;
        line << key << " version=" << options.version << " status=" << status;
        if (expected != answers.end()) {
            line << " expected=" << expected->second;
        }
        if (result) {
            line << " max_flow=" << result->stats.max_flow << " pushes=" << result->stats.pushes
                 << " relabels=" << result->stats.relabels
                 << " global_relabels=" << result->stats.global_relabels
                 << " time_ms=" << std::fixed << std::setprecision(6) << result->time_ms;
        }
        if (!message.empty()) {
            line << " message=" << message;
        }
        std::cout << line.str() << std::endl;
        log << line.str() << std::endl;
    }
    std::ostringstream summary;
    summary << "total=" << paths.size() << " passed=" << passed
            << " failed=" << failed << " timeouts=" << timeouts;
    std::cout << summary.str() << std::endl;
    log << summary.str() << std::endl;
    return failed ? 1 : 0;
}

int main(int argc, char* argv[]) {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    try {
        Options options;
        for (int i = 1; i < argc; i++) {
            std::string argument = argv[i];
            auto value = [&]() -> std::string {
                if (i + 1 >= argc) {
                    throw std::runtime_error("Missing value for " + argument);
                }
                return argv[++i];
            };
            if (argument == "--version") {
                options.version = value();
            } else if (argument == "--run_tests") {
                options.run_tests = true;
            } else if (argument == "--stats") {
                options.show_stats = true;
            } else if (argument == "--tests-dir") {
                options.tests_dir = value();
            } else if (argument == "--report-dir") {
                options.report_dir = value();
            } else if (argument == "--time-limit") {
                auto text = value();
                size_t parsed = 0;
                options.time_limit = std::stod(text, &parsed);
                if (parsed != text.size() || !std::isfinite(options.time_limit) || options.time_limit <= 0) {
                    throw std::runtime_error("Time limit must be a positive number of seconds");
                }
            } else if (argument == "--generate") {
                auto text = value();
                size_t parsed = 0;
                options.generate_n = std::stoi(text, &parsed);
                if (parsed != text.size() || options.generate_n < 4) {
                    throw std::runtime_error("Generation requires an integer N >= 4");
                }
            } else if (argument == "--help") {
                std::cout << "solution --version baseline|optimized|gr|hl [--stats] < graph.txt\n"
                             "solution --version baseline|optimized|gr|hl --run_tests "
                             "[--tests-dir tests] [--report-dir report]\n"
                             "solution --generate N > graph.txt\n"
                             "--time-limit seconds: algorithm-only limit, default 60\n";
                return 0;
            } else {
                throw std::runtime_error("Unknown option: " + argument);
            }
        }
        if (options.version != "baseline" && options.version != "optimized" &&
            options.version != "gr" && options.version != "hl") {
            throw std::runtime_error("Version must be baseline, optimized, gr or hl");
        }
        if (options.generate_n) {
            if (options.run_tests) {
                throw std::runtime_error("Choose either --generate or --run_tests");
            }
            GenerateGraph(options.generate_n);
            return 0;
        }
        if (options.run_tests) {
            return RunTests(options);
        }
        int n, m, source, sink;
        ReadHeader(std::cin, n, m, source, sink);
        auto graph = ReadData(std::cin, n, m);
        auto result = Solve(graph, source, sink, options);
        std::cout << result.stats.max_flow << '\n';
        if (options.show_stats) {
            PrintStats(result.stats, result.time_ms);
        }
    } catch (const TimeLimitReached&) {
        std::cerr << "time_limit_exceeded=1\n";
        return 124;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
    return 0;
}
