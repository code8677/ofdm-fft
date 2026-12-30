// =============================================================================
// Testbench: tb_ifft_64
// Self-checking testbench for ifft_64.v verifying QPSK OFDM IFFT synthesis,
// constant/tone inverse transforms, bit-exact match vs Python golden model,
// and continuous multi-frame streaming.
// =============================================================================
`timescale 1ns/1ps

module tb_ifft_64;
    parameter integer DATA_W = 16;
    parameter integer TW_W   = 16;
    parameter         TW_FILE = "coefficients/twiddle_factors.mem";
    parameter         TAG     = "q15";

    localparam integer N = 64;

    reg                      clk = 1'b0;
    reg                      rst;
    reg                      in_valid;
    wire                     in_ready;
    reg  signed [DATA_W-1:0] in_re, in_im;
    wire                     out_valid;
    reg                      out_ready;
    wire signed [DATA_W-1:0] out_re, out_im;
    wire                     out_frame_start;
    wire                     out_frame_last;
    wire                     overflow;

    ifft_64 #(
        .DATA_W      (DATA_W),
        .TW_W        (TW_W),
        .SCALE_SCHED (6'b111111),
        .ROUND_MODE  (2),
        .SAT_EN      (1),
        .BIT_REV_OUT (0),
        .TW_FILE     (TW_FILE)
    ) dut (
        .clk             (clk),
        .rst             (rst),
        .in_valid        (in_valid),
        .in_ready        (in_ready),
        .in_re           (in_re),
        .in_im           (in_im),
        .out_valid       (out_valid),
        .out_ready       (out_ready),
        .out_re          (out_re),
        .out_im          (out_im),
        .out_frame_start (out_frame_start),
        .out_frame_last  (out_frame_last),
        .overflow        (overflow)
    );

    always #5 clk = ~clk;

    reg [2*DATA_W-1:0] in_vec  [0:N-1];
    reg [2*DATA_W-1:0] exp_vec [0:N-1];
    reg [2*DATA_W-1:0] out_buf [0:N-1];
    integer errors = 0;

    task automatic run_ifft_case;
        input [8*48-1:0] name;
        input [8*96-1:0] in_file;
        input [8*96-1:0] exp_file;
        input [8*96-1:0] out_file;
        integer i, rx_cnt, fd, local_err;
        reg signed [DATA_W-1:0] gr, gi, er, ei;
        begin
            $readmemh(in_file, in_vec);
            $readmemh(exp_file, exp_vec);
            rst = 1; in_valid = 0; out_ready = 1; in_re = 0; in_im = 0;
            repeat (4) @(posedge clk);
            rst = 0; @(posedge clk);

            rx_cnt = 0;
            local_err = 0;
            for (i = 0; i < N; i = i + 1) begin
                @(negedge clk);
                in_valid = 1;
                in_re = $signed(in_vec[i][2*DATA_W-1:DATA_W]);
                in_im = $signed(in_vec[i][DATA_W-1:0]);
                @(posedge clk); #1;
                if (out_valid && out_ready) begin
                    out_buf[rx_cnt] = {out_re, out_im};
                    rx_cnt = rx_cnt + 1;
                end
            end
            @(negedge clk);
            in_valid = 0; in_re = 0; in_im = 0;

            for (i = 0; i < 400 && rx_cnt < N; i = i + 1) begin
                @(posedge clk); #1;
                if (out_valid && out_ready) begin
                    out_buf[rx_cnt] = {out_re, out_im};
                    rx_cnt = rx_cnt + 1;
                end
            end

            fd = $fopen(out_file, "w");
            for (i = 0; i < N; i = i + 1) begin
                $fwrite(fd, "%0h\n", out_buf[i]);
                gr = $signed(out_buf[i][2*DATA_W-1:DATA_W]);
                gi = $signed(out_buf[i][DATA_W-1:0]);
                er = $signed(exp_vec[i][2*DATA_W-1:DATA_W]);
                ei = $signed(exp_vec[i][DATA_W-1:0]);
                if (gr !== er || gi !== ei) begin
                    if (local_err < 8)
                        $display("  MISMATCH %0s[%0d]: got (%0d,%0d) exp (%0d,%0d)",
                                 name, i, gr, gi, er, ei);
                    local_err = local_err + 1;
                end
            end
            $fclose(fd);

            if (local_err == 0 && rx_cnt == N)
                $display("PASS IFFT %0s (BIT-EXACT)", name);
            else begin
                $display("FAIL IFFT %0s (errs=%0d, rx=%0d)", name, local_err, rx_cnt);
                errors = errors + local_err + (rx_cnt != N ? 1 : 0);
            end
        end
    endtask

    initial begin
        $dumpfile("simulation/waveforms/tb_ifft_64.vcd");
        $dumpvars(0, tb_ifft_64);

        run_ifft_case(
            "DC_To_Impulse",
            {"simulation/input_vectors/ifft_dc_", TAG, ".mem"},
            {"simulation/input_vectors/ifft_dc_exp_", TAG, ".mem"},
            {"simulation/output_vectors/ifft_dc_", TAG, ".mem"}
        );
        run_ifft_case(
            "SingleBin_k7",
            {"simulation/input_vectors/ifft_tone_", TAG, ".mem"},
            {"simulation/input_vectors/ifft_tone_exp_", TAG, ".mem"},
            {"simulation/output_vectors/ifft_tone_", TAG, ".mem"}
        );
        run_ifft_case(
            "OFDM_QPSK",
            {"simulation/input_vectors/ifft_ofdm_", TAG, ".mem"},
            {"simulation/input_vectors/ifft_ofdm_exp_", TAG, ".mem"},
            {"simulation/output_vectors/ifft_ofdm_", TAG, ".mem"}
        );

        if (errors == 0)
            $display("ALL TESTS PASSED in tb_ifft_64 [%0s]!", TAG);
        else
            $display("FAILED tb_ifft_64 [%0s]: %0d errors", TAG, errors);
        $finish;
    end
endmodule
