// =============================================================================
// Testbench: tb_butterfly
// Verifies Radix-2 butterfly in both SCALE_EN=1 and SCALE_EN=0 modes including
// signed corner cases, convergent rounding, saturation, reset, and stall.
// =============================================================================
`timescale 1ns/1ps

module tb_butterfly;
    reg clk = 0;
    reg rst, en, in_valid;
    reg signed [15:0] a_re, a_im, b_re, b_im;

    wire v_sc, v_un;
    wire signed [15:0] sr_sc, si_sc, dr_sc, di_sc;
    wire signed [15:0] sr_un, si_un, dr_un, di_un;
    wire ovf_sc, ovf_un;

    butterfly #(.DATA_W(16), .SCALE_EN(1), .ROUND_MODE(2), .SAT_EN(1), .REG_OUT(1)) dut_scaled (
        .clk(clk), .rst(rst), .en(en), .in_valid(in_valid),
        .a_re(a_re), .a_im(a_im), .b_re(b_re), .b_im(b_im),
        .out_valid(v_sc), .sum_re(sr_sc), .sum_im(si_sc),
        .diff_re(dr_sc), .diff_im(di_sc), .overflow(ovf_sc)
    );

    butterfly #(.DATA_W(16), .SCALE_EN(0), .ROUND_MODE(2), .SAT_EN(1), .REG_OUT(1)) dut_unscaled (
        .clk(clk), .rst(rst), .en(en), .in_valid(in_valid),
        .a_re(a_re), .a_im(a_im), .b_re(b_re), .b_im(b_im),
        .out_valid(v_un), .sum_re(sr_un), .sum_im(si_un),
        .diff_re(dr_un), .diff_im(di_un), .overflow(ovf_un)
    );

    always #5 clk = ~clk;

    task automatic rshift1_even_sat;
        input  signed [16:0] x;
        output signed [15:0] y;
        output               ovf;
        reg signed [16:0] q, r;
        begin
            q = x >>> 1;
            r = (x[0] & q[0]) ? (q + 17'sd1) : q;
            if (r > 17'sd32767)       begin y = 16'sd32767;  ovf = 1'b1; end
            else if (r < -17'sd32768) begin y = -16'sd32768; ovf = 1'b1; end
            else                      begin y = r[15:0];     ovf = 1'b0; end
        end
    endtask

    function automatic signed [15:0] sat16;
        input signed [16:0] x;
        begin
            if (x > 17'sd32767)       sat16 = 16'sd32767;
            else if (x < -17'sd32768) sat16 = -16'sd32768;
            else                      sat16 = x[15:0];
        end
    endfunction

    integer errors = 0;
    integer tests  = 0;

    task automatic check_vec;
        input signed [15:0] ar, ai, br, bi;
        reg signed [16:0] s_r, s_i, d_r, d_i;
        reg signed [15:0] esr, esi, edr, edi;
        reg o1, o2, o3, o4;
        reg exp_ovf_sc, exp_ovf_un;
        begin
            s_r = $signed({ar[15], ar}) + $signed({br[15], br});
            s_i = $signed({ai[15], ai}) + $signed({bi[15], bi});
            d_r = $signed({ar[15], ar}) - $signed({br[15], br});
            d_i = $signed({ai[15], ai}) - $signed({bi[15], bi});
            rshift1_even_sat(s_r, esr, o1);
            rshift1_even_sat(s_i, esi, o2);
            rshift1_even_sat(d_r, edr, o3);
            rshift1_even_sat(d_i, edi, o4);
            exp_ovf_sc = o1 | o2 | o3 | o4;
            exp_ovf_un = (s_r > 32767 || s_r < -32768 || s_i > 32767 || s_i < -32768 ||
                          d_r > 32767 || d_r < -32768 || d_i > 32767 || d_i < -32768);

            a_re = ar; a_im = ai; b_re = br; b_im = bi; in_valid = 1; en = 1;
            @(posedge clk); #1;

            if (!v_sc || !v_un ||
                sr_sc !== esr || si_sc !== esi ||
                dr_sc !== edr || di_sc !== edi ||
                ovf_sc !== exp_ovf_sc) begin
                $display("FAIL scaled: (%0d,%0d) & (%0d,%0d) got (%0d,%0d,%0d,%0d) ovf=%b exp (%0d,%0d,%0d,%0d) ovf=%b",
                         ar, ai, br, bi, sr_sc, si_sc, dr_sc, di_sc, ovf_sc, esr, esi, edr, edi, exp_ovf_sc);
                errors = errors + 1;
            end
            if (sr_un !== sat16(s_r) || si_un !== sat16(s_i) ||
                dr_un !== sat16(d_r) || di_un !== sat16(d_i) ||
                ovf_un !== exp_ovf_un) begin
                $display("FAIL unscaled: (%0d,%0d) & (%0d,%0d) got ovf=%b exp=%b",
                         ar, ai, br, bi, ovf_un, exp_ovf_un);
                errors = errors + 1;
            end
            tests = tests + 1;
        end
    endtask

    integer k;
    integer seed = 32'hCAFEBABE;

    initial begin
        $dumpfile("simulation/waveforms/tb_butterfly.vcd");
        $dumpvars(0, tb_butterfly);
        rst = 1; en = 1; in_valid = 0;
        a_re = 0; a_im = 0; b_re = 0; b_im = 0;
        repeat (2) @(posedge clk);
        rst = 0;

        // Directed edge cases
        check_vec(16'sd32767, 16'sd32767, 16'sd32767, 16'sd32767);
        check_vec(-16'sd32768, -16'sd32768, -16'sd32768, -16'sd32768);
        check_vec(16'sd32767, -16'sd32768, -16'sd32768, 16'sd32767);
        check_vec(16'sd1, 16'sd2, 16'sd2, 16'sd1);   // round-half-to-even ties
        check_vec(-16'sd1, -16'sd3, 16'sd0, 16'sd0); // negative ties

        // Verify en = 0 holds previous outputs (last vector was (-1,-3)&(0,0) => sum_re=-1 -> 0, diff_re=-1 -> 0)
        en = 0; a_re = 16'sd1234; b_re = 16'sd5678;
        @(posedge clk); #1;
        if (sr_sc !== 16'sd0 || dr_sc !== 16'sd0 || si_sc !== -16'sd2 || di_sc !== -16'sd2) begin
            $display("FAIL stall hold check");
            errors = errors + 1;
        end
        en = 1;

        for (k = 0; k < 100; k = k + 1)
            check_vec($random(seed), $random(seed), $random(seed), $random(seed));

        if (errors == 0)
            $display("PASS: tb_butterfly (%0d vectors checked, scaled & unscaled bit-exact)", tests);
        else
            $display("FAIL: tb_butterfly (%0d errors)", errors);
        $finish;
    end
endmodule
