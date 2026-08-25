-- cic_decimator_tb.vhd
--
-- Banco de pruebas del diezmador CIC. No comprueba nada por sí mismo: vuelca
-- las muestras de salida a un fichero de texto que verifica el modelo dorado
-- en Python (fpga/sim/check_cic.py).
--
-- Se hace así a propósito. Un CIC "parece" bien en un visor de ondas incluso
-- cuando el escalado está mal o el rechazo de alias es insuficiente; lo que
-- de verdad decide es la comparación numérica contra scipy.

library ieee;
    use ieee.std_logic_1164.all;
    use ieee.numeric_std.all;
    use ieee.math_real.all;

library std;
    use std.textio.all;

entity cic_decimator_tb is
    generic (
        --! Se pasan por línea de órdenes desde vsim (-g) para poder barrer
        --! varios casos sin recompilar.
        G_DECIM     : positive := 8;
        G_SHIFT     : natural  := 12;
        G_TONE_HZ   : real     := 10000.0;
        G_ALIAS_HZ  : real     := 240000.0;
        G_FS_HZ     : real     := 2000000.0;
        G_SAMPLES   : positive := 8192;
        G_OUTFILE   : string   := "cic_out.txt"
    );
end entity;

architecture tb of cic_decimator_tb is

    constant CLK_PERIOD : time := 10 ns;

    signal clock      : std_logic := '0';
    signal reset      : std_logic := '1';
    signal decimation : unsigned(15 downto 0) := to_unsigned(G_DECIM, 16);
    signal out_shift  : unsigned(7 downto 0)  := to_unsigned(G_SHIFT, 8);

    signal in_sample  : signed(15 downto 0) := (others => '0');
    signal in_valid   : std_logic := '0';
    signal out_sample : signed(15 downto 0);
    signal out_valid  : std_logic;

    signal done       : boolean := false;

begin

    clock <= not clock after CLK_PERIOD/2 when not done else '0';

    U_dut : entity work.cic_decimator
        generic map (
            N_STAGES     => 4,
            M_DELAY      => 1,
            R_MAX        => 64,
            INPUT_WIDTH  => 16,
            OUTPUT_WIDTH => 16
        )
        port map (
            clock      => clock,
            reset      => reset,
            decimation => decimation,
            out_shift  => out_shift,
            in_sample  => in_sample,
            in_valid   => in_valid,
            out_sample => out_sample,
            out_valid  => out_valid
        );

    -- Estímulo: un tono dentro de la banda que debe sobrevivir al diezmado y
    -- otro colocado donde se plegaría encima, que debe quedar rechazado.
    stim : process
        variable t   : real;
        variable v   : real;
    begin
        reset <= '1';
        wait for CLK_PERIOD*10;
        reset <= '0';
        wait until rising_edge(clock);

        for n in 0 to G_SAMPLES-1 loop
            t := real(n) / G_FS_HZ;
            v := 0.35 * sin(2.0*MATH_PI*G_TONE_HZ*t)
               + 0.35 * sin(2.0*MATH_PI*G_ALIAS_HZ*t);
            in_sample <= to_signed(integer(round(v * 32767.0)), 16);
            in_valid  <= '1';
            wait until rising_edge(clock);
        end loop;

        in_valid <= '0';
        wait for CLK_PERIOD*50;
        done <= true;
        wait;
    end process;

    -- Volcado de la salida.
    dump : process(clock)
        file     f      : text open write_mode is G_OUTFILE;
        variable l      : line;
        variable opened : boolean := false;
    begin
        if rising_edge(clock) then
            if out_valid = '1' then
                write(l, integer'image(to_integer(out_sample)));
                writeline(f, l);
            end if;
        end if;
    end process;

end architecture;
