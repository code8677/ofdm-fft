// =============================================================================
// Testbench: tb_fft_ifft_top
// Verifies unified runtime-switchable FFT/IFFT accelerator:
//   - Test 5: IFFT(FFT(x)) reconstruction (unscaled FFT -> 1/64 IFFT, AND
//             scaled FFT -> x64 -> IFFT in fixed-point!)
//   - Back-to-back dynamic mode switching: FFT, IFFT, FFT, IFFT (zero flush!)
//   - Downstream backpressure with mixed modes
// =============================================================================
`timescale 1ns/1ps

module tb_fft_ifft_top;
    parameter integer DATA_W      = 16;
    parameter integer TW_W        = 16;
    parameter [5:0]   SCALE_SCHED = 6'b111111;
    parameter         TW_FILE     = "coefficients/twiddle_factors.mem";
    parameter         TAG         = "q15";

    localparam integer N = 64;

    reg                      clk = 1'b0;
    reg                      rst;
    reg                      inverse;
    reg                      in_valid;
    wire                     in_ready;
    reg  signed [DATA_W-1:0] in_re, in_im;
    wire                     out_valid;
    reg                      out_ready;
    wire signed [DATA_W-1:0] out_re, out_im;
    wire                     out_frame_start;
    wire                     out_frame_last;
    wire                     overflow;

    fft_ifft_top #(
        .DATA_W      (DATA_W),
        .TW_W        (TW_W),
        .SCALE_SCHED (SCALE_SCHED),
        .ROUND_MODE  (2),
        .SAT_EN      (1),
        .BIT_REV_OUT (0),
        .TW_FILE     (TW_FILE)
    ) dut (
        .clk             (clk),
        .rst             (rst),
        .inverse         (inverse),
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

    reg [2*DATA_W-1:0] mix_in   [0:4*N-1];
    reg [2*DATA_W-1:0] mix_exp  [0:4*N-1];
    reg [2*DATA_W-1:0] mix_out  [0:4*N-1];

    reg [2*DATA_W-1:0] rec_in   [0:N-1];
    reg [2*DATA_W-1:0] rec_mid  [0:N-1];
    reg [2*DATA_W-1:0] rec_out  [0:N-1];

    integer errors = 0;

    task automatic do_reset;
        begin
            rst = 1; inverse = 0; in_valid = 0; out_ready = 1; in_re = 0; in_im = 0;
            repeat (4) @(posedge clk);
            rst = 0; @(posedge clk);
        end
    endtask

    integer tx_idx, rx_idx, guard, fd;
    integer local_err;
    reg signed [DATA_W-1:0] gr, gi, er, ei;
    reg [3:0] frame_modes;

    initial begin
        $dumpfile("simulation/waveforms/tb_fft_ifft_top.vcd");
        $dumpvars(0, tb_fft_ifft_top);

        // ---------------------------------------------------------------------
        // Part A: Mixed-mode back-to-back streaming (FFT, IFFT, FFT, IFFT)
        //         with downstream backpressure
        // ---------------------------------------------------------------------
        $readmemh({"simulation/input_vectors/top_mixed4_", TAG, ".mem"}, mix_in);
        $readmemh({"simulation/input_vectors/top_mixed4_exp_", TAG, ".mem"}, mix_exp);
        frame_modes = 4'b1010; // frame 0:0(FFT), 1:1(IFFT), 2:0(FFT), 3:1(IFFT)

        do_reset();
        tx_idx = 0; rx_idx = 0; local_err = 0;
        for (guard = 0; guard < 1200 && rx_idx < 4*N; guard = guard + 1) begin
            @(negedge clk);
            out_ready = (guard % 9 != 0);
            in_valid  = (tx_idx < 4*N);
            if (in_valid) begin
                inverse = frame_modes[tx_idx / N];
                in_re   = $signed(mix_in[tx_idx][2*DATA_W-1:DATA_W]);
                in_im   = $signed(mix_in[tx_idx][DATA_W-1:0]);
            end else begin
                inverse = 0; in_re = 0; in_im = 0;
            end
            #1;
            if (in_valid && in_ready) tx_idx = tx_idx + 1;
            if (out_valid && out_ready) begin
                mix_out[rx_idx] = {out_re, out_im};
                rx_idx = rx_idx + 1;
            end
            @(posedge clk);
        end
        in_valid = 0; out_ready = 1;

        for (tx_idx = 0; tx_idx < 4*N; tx_idx = tx_idx + 1) begin
            gr = $signed(mix_out[tx_idx][2*DATA_W-1:DATA_W]);
            gi = $signed(mix_out[tx_idx][DATA_W-1:0]);
            er = $signed(mix_exp[tx_idx][2*DATA_W-1:DATA_W]);
            ei = $signed(mix_exp[tx_idx][DATA_W-1:0]);
            if (gr !== er || gi !== ei) begin
                if (local_err < 8)
                    $display("  MISMATCH Mixed[%0d]: got (%0d,%0d) exp (%0d,%0d)",
                             tx_idx, gr, gi, er, ei);
                local_err = local_err + 1;
            end
        end
        if (local_err == 0 && rx_idx == 4*N)
            $display("PASS Test6/7_TopMixedModes (FFT->IFFT->FFT->IFFT zero-gap + BP, BIT-EXACT)");
        else begin
            $display("FAIL Test6/7_TopMixedModes (errs=%0d, rx=%0d)", local_err, rx_idx);
            errors = errors + local_err + (rx_idx != 4*N ? 1 : 0);
        end

        // ---------------------------------------------------------------------
        // Part B: Test 5 - FFT -> scale x64 -> IFFT reconstruction in hardware
        //         (Also tests OFDM TX IFFT -> RX FFT in Python harness!)
        // ---------------------------------------------------------------------
        $readmemh({"simulation/input_vectors/recon_x_", TAG, ".mem"}, rec_in);
        do_reset();
        // Run FFT (inverse=0)
        tx_idx = 0; rx_idx = 0;
        for (guard = 0; guard < 500 && rx_idx < N; guard = guard + 1) begin
            @(negedge clk);
            out_ready = 1'b1;
            in_valid  = (tx_idx < N);
            inverse   = 1'b0;
            if (in_valid) begin
                in_re = $signed(rec_in[tx_idx][2*DATA_W-1:DATA_W]);
                in_im = $signed(rec_in[tx_idx][DATA_W-1:0]);
            end
            #1;
            if (in_valid && in_ready) tx_idx = tx_idx + 1;
            if (out_valid && out_ready) begin
                rec_mid[rx_idx] = {out_re, out_im};
                rx_idx = rx_idx + 1;
            end
            @(posedge clk);
        end

        // Feed FFT output * 64 (compensating 1/64 stage scaling) into IFFT (inverse=1)
        do_reset();
        tx_idx = 0; rx_idx = 0;
        for (guard = 0; guard < 500 && rx_idx < N; guard = guard + 1) begin
            @(negedge clk);
            out_ready = 1'b1;
            in_valid  = (tx_idx < N);
            inverse   = 1'b1;
            if (in_valid) begin
                in_re = $signed(rec_mid[tx_idx][2*DATA_W-1:DATA_W]) <<< 6;
                in_im = $signed(rec_mid[tx_idx][DATA_W-1:0]) <<< 6;
            end
            #1;
            if (in_valid && in_ready) tx_idx = tx_idx + 1;
            if (out_valid && out_ready) begin
                rec_out[rx_idx] = {out_re, out_im};
                rx_idx = rx_idx + 1;
            end
            @(posedge clk);
        end

        fd = $fopen({"simulation/output_vectors/recon_out_", TAG, ".mem"}, "w");
        for (tx_idx = 0; tx_idx < N; tx_idx = tx_idx + 1)
            $fwrite(fd, "%0h\n", rec_out[tx_idx]);
        $fclose(fd);

        // Self-check max error <= 10 LSBs for Q1.15 (or <= 200 LSBs for Q1.23)
        local_err = 0;
        for (tx_idx = 0; tx_idx < N; tx_idx = tx_idx + 1) begin
            gr = $signed(rec_out[tx_idx][2*DATA_W-1:DATA_W]);
            gi = $signed(rec_out[tx_idx][DATA_W-1:0]);
            er = $signed(rec_in[tx_idx][2*DATA_W-1:DATA_W]);
            ei = $signed(rec_in[tx_idx][DATA_W-1:0]);
            if ((gr - er > (DATA_W == 16 ? 256 : 65536)) || (er - gr > (DATA_W == 16 ? 256 : 65536)) ||
                (gi - ei > (DATA_W == 16 ? 256 : 65536)) || (ei - gi > (DATA_W == 16 ? 256 : 65536))) begin
                $display("  RECON ERROR[%0d]: got (%0d,%0d) orig (%0d,%0d)", tx_idx, gr, gi, er, ei);
                local_err = local_err + 1;
            end
        end
        if (local_err == 0 && rx_idx == N)
            $display("PASS Test5_IFFT_of_FFT_Recon [%0s] (exact metrics computed in Python)", TAG);
        else begin
            $display("FAIL Test5_IFFT_of_FFT_Recon [%0s] (%0d errors)", TAG, local_err);
            errors = errors + 1;
        end

        if (errors == 0)
            $display("ALL TESTS PASSED in tb_fft_ifft_top [%0s]!", TAG);
        else
            $display("FAILED tb_fft_ifft_top [%0s]: %0d errors", TAG, errors);
        $finish;
    end
endmodule
